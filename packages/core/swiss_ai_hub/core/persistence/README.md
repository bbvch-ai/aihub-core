# Persistence

Entities live here as documents with their repository methods as class methods: schema and data access in one class. Two
ODMs serve them while #1634 moves the platform from MongoEngine (synchronous) to Beanie (async):

- **Beanie** serves the entities listed in `BeanieInitializer.DOCUMENT_MODELS`: `AgentConfigEntityDocument` and
  `NotificationEntity` (#1961), `AgentClassEntity`, `ThreadEntity` and `DiscoveryRoundEntity` (#1962), and the access,
  user and OpenWebUI entities (#1963): `RoleEntity`, `BearerToken`, `TenantMetadataEntity`, `UserTenantRoleEntity`,
  `UserDashboardEntity`, `OpenWebuiAccountEntity` and `OpenWebuiKnowledgeEntryEntity`. The bot's own
  `ConversationEntity`, `ConversationTracker` and `PathEntity` (#1966) live in `packages/bot` and are listed in its
  `BotDocumentModels.DOCUMENT_MODELS`.
- **MongoEngine** serves every other entity, including `ProcessConfigEntityDocument` and `ProcessClassEntity`, which
  stay until it is decided whether Process is kept.

Both write the same document shapes to the same collections, so an entity moves on its own, without a data migration,
and the previous release can still read what the new one writes.

## Porting an entity to Beanie

1. **Model.** Subclass `beanie.Document` with typed Pydantic fields. A localised field is a
   `swiss_ai_hub.core.i18n.locale_string.LocaleString`; the MongoEngine `LocaleStringEntity` stays for the entities not
   yet ported. An embedded type that a MongoEngine entity still embeds gets a Pydantic twin with the same fields and
   methods (`agents/event_spec.py` next to `process/event_spec_entity.py`, `form/stored_config_specs.py` next to
   `form/config_specs_entity.py`); one embedded nowhere else simply becomes Pydantic (`User`, `AgentInstanceRef`). A
   source document with `strict: False` gets `model_config = ConfigDict(extra="allow")`, so fields it does not declare
   survive a write. A field MongoEngine stored under another name (`db_field="_version"`) keeps it as an alias
   (`Field(alias="_version")`, with `populate_by_name=True`). A string primary key (`StringField(primary_key=True)`)
   becomes `id: str`. A `clean()` check becomes a `model_validator` with `validate_on_save = True`, so it still runs
   before every save, raising Pydantic's `ValidationError` instead of MongoEngine's.
2. **Settings, for the shape MongoEngine wrote.**
   - `keep_nulls = False`: an unset field is left out, not stored as `null`.
   - `use_state_management = True` with `state_management_replace_objects = True`: `save_changes()` writes only the
     changed fields and rewrites a changed field whole. Without the second setting, a key removed from a dict field
     survives in storage, because Beanie writes dotted `$set` paths.
   - `indexes`: the same keys as the MongoEngine `meta`. pymongo derives the same index names
     (`agent_class_1_agent_id_1`), so `init_beanie` does not clash with indexes MongoEngine already built.
3. **Writes.** `insert()` for a new document, `save_changes()` for an update, `delete()` to remove one. Never `save()`
   or `replace()`: both rewrite the whole document.
4. **Repository methods** become `async` and keep their names, except `find_all`: Beanie's own `find_all` returns a
   query that `delete_all` relies on, so it must not be overridden (`list_all` instead). MongoEngine paths with `__`
   (`config_data__user_memory__x`) become dotted (`config_data.user_memory.x`).
5. **Signals.** Beanie has no global signals. A MongoEngine `post_save`/`post_delete` receiver becomes an
   `@after_event(Insert, Replace, Save, SaveChanges, Delete)` method on the document. Like a signal, it fires only for
   writes through a document instance, not for query-level `update`. Unlike MongoEngine, a query-level `delete` fires
   nothing either (MongoEngine deleted document by document while a receiver was connected), so a bulk delete that a
   hook must see calls the hook itself (`RoleEntity.delete_roles_of_tenant`). Duplicate keys raise pymongo's
   `DuplicateKeyError`, not `NotUniqueError`.
6. **Register** the document in `BeanieInitializer.DOCUMENT_MODELS`. Every runtime that reads it must initialise that
   list next to its MongoEngine connection: today the API lifespan, the sysadmin API, the process runner, the bot
   lifetime manager and the agent runner. A document only one service owns stays in that service and is passed as
   `BeanieInitializer.initialize(client, service_document_models)`, as the bot does with `BotDocumentModels`; that
   service's `beanie_document_models` test fixture adds it too.
7. **Tests.** Mark them `beanie` (see `swiss_ai_hub.core.testing.beanie_isolation`). The package's
   `beanie_document_models` fixture already returns `DOCUMENT_MODELS`. Keep a readback test that reads what the port
   writes through a replica of the old MongoEngine class, as `agents/tests/unit/test_agent_config_entity_document.py`
   does.

## Callers

A Beanie read is awaited on the event loop. What a caller needs depends on what it is:

- **An `async` caller** awaits the method. Drop any `asyncio.to_thread` hop around it.
- **A synchronous chain reached from async code** (DTO factories, validators): make the chain `async` when it is short.
  When it is long, or in code that may be removed (the Process walkthrough DTOs), load what it needs up front in one
  query and pass the result down: `AgentConfigEntityDocument.find_for_instances`.
- **A caller that also reads MongoEngine entities** (the cron scheduler's snapshot, the OpenWebUI provisioner) awaits
  the Beanie read and keeps only the MongoEngine read in a worker thread.

Pitfalls found in the first port:

- A Beanie document cannot be constructed before `init_beanie`, not even in memory. A test that builds one needs the
  `beanie_test_database` fixture.
- `init_beanie` binds the classes for the whole process to one client, and that client only works on the loop it was
  created on. The API lifespan initialises on its own loop in tests, so `clean_beanie_collections` binds again before
  every `beanie` test.
- A module-scoped API client whose requests reach a Beanie entity starts the lifespan on its own loop unless the fixture
  runs on the session loop: `@pytest_asyncio.fixture(scope="module", loop_scope="session")`, depending on
  `beanie_test_database`, with the module marked `beanie`. Which requests reach one can depend on data earlier tests
  left behind (`/my-account` lists agent profiles only once a class exists), so such a failure shows only in a full run.
- `cachetools.cached` on an `async` function caches the coroutine, which can be awaited only once. Caching the result by
  hand is not enough either: a synchronous lookup filled the cache before the next caller looked, an awaited one does
  not, so concurrent callers (`asyncio.gather`, one task per NATS message) all miss and repeat the lookup. Cache the
  lookup task, stored before the first `await`, await it through `asyncio.shield`, and evict it when it fails
  (`ThreadService._fetch_minimal_agent_dto`, `WebSocketSender.get_users_in_thread`).
- Since #1963 every permission check reads `RoleEntity` (`AccessChecker.from_user` is async), so every API client
  fixture whose requests carry a permission check follows the module-scoped rule above.
- A pytest-bdd step cannot reach a Beanie document: `@async_test` runs it in `asyncio.run()`, on a loop of its own.
  #1963 rewrote such scenarios as plain `async` tests marked `beanie`.
- A ported method handed to `run_in_threadpool` or `asyncio.to_thread` raises nothing: the thread returns an unawaited
  coroutine, which is truthy. Grep for both whenever a method becomes async, not only for its direct calls.
- Beanie validates a row while loading it, so a stored row the model rejects (a required field missing) fails the whole
  `find(...).to_list()`. A loop that must clean every row despite a bad one reads and `$set`s the raw rows
  (`RoleEntity.revoke_access_rules_under_from_all_roles`).
- A test that drives an app through `TestClient` runs it on the client's own loop: give the app a lifespan that
  initialises Beanie, and read or seed documents through `client.portal.call(...)`.

## Effort per port

Measured from the diffs. Wall-clock time was not measured.

| What                                        | #1961: `agent_configs`, `notifications` | #1962: `agent_classes`, `threads`, `discovery_rounds` | #1963: access, user, OpenWebUI (7 collections) | #1966: bot conversations, trackers, paths |
| ------------------------------------------- | --------------------------------------- | ----------------------------------------------------- | ---------------------------------------------- | ----------------------------------------- |
| Production files changed                    | 32                                      | 33                                                    | 69                                             | 17                                        |
| Entity call sites now awaited               | 41                                      | 62                                                    | 130                                            | 44                                        |
| Synchronous chains given a prefetch instead | 1                                       | 1 (the same Process walkthrough chain)                | 0                                              | 0                                         |
| Test files changed or added                 | 26                                      | 18                                                    | 75                                             | 6                                         |
| Runtimes that start Beanie                  | 1 (API)                                 | 3 (API, process runner, bot)                          | 5 (adds agent runner, sysadmin API)            | 5 (the bot also binds its own documents)  |

Most of the work was not in the entities but in their callers: the save-path validators, the startup migrations shared
with Process, and DTO factories that read entities. Expect the waves whose entities sit behind many synchronous helpers
(threads, events) to cost more per collection than this one. #1963 bears that out: `AccessChecker.from_user` reads
`RoleEntity`, so going async rippled through every permission check and auth handler, and most of its test changes are
BDD scenarios rewritten as async tests. #1966 was the opposite case: the bot was already async throughout, so its port
is mostly `await` added along one call chain (`BaseChatBot` → `CompletionHandler` → the entities), with no prefetches.
