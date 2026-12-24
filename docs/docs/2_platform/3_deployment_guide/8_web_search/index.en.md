---
title: Web search
description: How Open-WebUI and agents fetch results from the web through the platform's self-hosted SearXNG instance, and how to customise the engine list.
---

# Web search

Open-WebUI's "web search" feature is wired to a self-hosted [SearXNG](https://docs.searxng.org/) meta-search instance
that ships with the platform. SearXNG forwards each query to a curated set of upstream search engines, merges the
results, and returns them to Open-WebUI without ever logging the user's identity to the upstream providers.

This page explains the engine set, why it was chosen, and how to change it.

## Why SearXNG

SearXNG is the privacy-aware search aggregator behind the platform's web-search feature. Compared to a single hosted
search API, it has three advantages that matter to a self-hosted, data-sovereignty-focused deployment:

- **No vendor lock-in.** Search is not bound to a single provider. Engines can be swapped without code changes.
- **No per-query cost.** SearXNG is open source and self-hosted; there is no metered API key that needs renewal.
- **Auditable egress.** The set of upstream engines is enumerated in configuration, so the outbound network surface is
  reviewable and stable.

## Active engine set

The platform ships with seven engines enabled in `infra/configs/searxng/settings.yml`. The list is privacy-first with a
Swiss/European lean, biased toward truly independent indexes:

| Engine     | Jurisdiction | Role                                                        |
| ---------- | ------------ | ----------------------------------------------------------- |
| Brave      | US           | Independent crawler/index, no tracking                      |
| DuckDuckGo | US           | Mature no-tracking policy; proxies Bing for breadth         |
| Mojeek     | UK           | Truly-independent crawler (not proxying Google or Bing)     |
| Qwant      | France/EU    | EU-jurisdiction, GDPR-native                                |
| Startpage  | Netherlands  | Anonymized Google results (Google quality without tracking) |
| Wikidata   | non-profit   | Structured knowledge graph                                  |
| Wikipedia  | non-profit   | Encyclopedic lookup                                         |

The corresponding outbound hostnames are documented in [Network requirements](../7_network_requirements/) so operators
can configure egress firewall rules.

## Engines that are not enabled

A few engines are intentionally absent from the default set, even though SearXNG supports them:

- **Google, Bing.** Direct access to Google and Bing trades meaningful privacy for marginal coverage. Coverage is
  preserved indirectly: Startpage proxies Google with tracking stripped, and DuckDuckGo proxies Bing.
- **Yandex, Baidu, 360search.** Russian and Chinese-jurisdiction engines are out of scope for a Swiss/EU-focused
  platform and raise compliance and censorship concerns.
- **Specialised category engines** (images, videos, news subengines, code search, file search). Open-WebUI's web-search
  feature only consumes general-category results today, so specialised engines would add egress with no benefit.

A few engines we would have liked to include cannot be enabled today:

- **Marginalia** (🇸🇪) — Swedish indie crawler with strong long-form content coverage. Disabled by default upstream and
  requires a per-deployment API key (see <https://about.marginalia-search.com/article/api/>).
- **Swisscows** (🇨🇭) — privacy-focused Swiss search; no SearXNG engine module exists.
- **Ecosia** (🇩🇪) — proxies Bing, no native SearXNG module.
- **Kagi** — paid commercial service, no SearXNG module.

## Customising the engine list

The active engines are controlled by the `keep_only` list in `infra/configs/searxng/settings.yml`:

```yaml
use_default_settings:
  engines:
    keep_only:
      - brave
      - duckduckgo
      - mojeek
      - qwant
      - startpage
      - wikidata
      - wikipedia
```

To add an engine, append its name to `keep_only`, regenerate the compose files (`make generate-compose`), and restart
the SearXNG container
(`docker compose -f infra/docker-compose.dev.yml --env-file .env up -d --no-deps --force-recreate searxng`). The full
upstream engine catalogue is in `/usr/local/searxng/searx/settings.yml` inside the container — running
`docker exec searxng grep "name:" /usr/local/searxng/searx/settings.yml` lists everything available.

::: warning
Some engines (Marginalia, several specialised ones) are flagged `disabled: true` upstream and require additional
configuration such as API keys. Adding them to `keep_only` alone will not enable them.
:::

::: tip
Whenever you change the engine list, update the [Network requirements](../7_network_requirements/) page so operators see
the new outbound hostnames.
:::

## Agents

Agents whose profile turns on **Web Search** query the same SearXNG instance, at `SEARXNG_BASE_URL`
(`http://searxng:8080` on the `backend` network; `http://localhost:8881` in `.env.dev` for agents run outside Docker).
They ask the engines a profile picks, or every engine above when it picks none, so the engine list here bounds what any
profile can use. The pages an agent reads whole go through the Playwright browser and `browser-proxy`, like the linked
pages agents read. See [Web search](../../10_chat_ui/5_websearch/#web-search-in-agents).

### Staan as the agents' search provider

A deployment with a [Staan](https://staan.ai) contract can have agents search through Staan, a European search API run
by Qwant and Ecosia on their own index. Staan answers through an API instead of scraped result pages, so a search does
not come back empty because an engine blocked the platform's address, and it returns the content of each page, which the
agent reads without opening the page in the browser. It also returns the passages of each page that match the search,
and often the day the page was published; the agent uses both. Open-WebUI's own web search for plain models stays on
SearXNG.

To turn it on, set `STAAN_API_KEY` in the deployment's `.env` from your secret store and recreate the Universal Agent
(`docker compose up -d universal_agent`). Never commit the key: `.env.dev` and `.env.prod` ship it empty, and an empty
key keeps agents on SearXNG. The agent sends its requests through `browser-proxy` (`STAAN_PROXY_URL`), so it still has
no internet access of its own; allow `api.staan.ai` in your egress rules (see
[Network requirements](../7_network_requirements/)).

- **Fallback.** When Staan cannot answer (unreachable, too slow, the key refused, the credit spent), the same search
  runs on SearXNG. The user sees a general notice that the premium search is temporarily unavailable; the reason is in
  the agent's logs and the run's trace (`staan: …` among the engines that did not answer). When only some queries of a
  search fail, only those run on SearXNG, Staan's other answers are kept and there is no notice. When SearXNG's engines
  refuse as well, the model is told that the search failed, not that nothing was found. Keep SearXNG deployed for this.
- **Time limit.** A request may take 10 seconds in total. A query that takes longer counts as failed.
- **Language.** Staan ranks results for a market: the profile's search language picks it, and `auto` uses the user's
  language. Staan has French, German and English markets only; Italian searches use the English market, which returns
  Swiss and international sources rather than Italian-language pages.
- **Profile settings.** The engine list, safe search and time range apply to SearXNG searches only. Staan returns at
  most ten results per query, also where a profile keeps more.
- **Cost.** Each query is one paid request; one search sends at most three.

### Date and country

The Universal Agent is told today's date and the country its users are in, with and without web search. It takes words
such as "current" or "next" from that date, is told to add no year to a search unless the user means one, and answers
questions that depend on the country (taxes, laws, prices, emergency numbers) for the deployment's country, saying so,
whatever language the question is in. A country, region or city the user names always wins.

Both come from the deployment's `.env`: `DEPLOYMENT_COUNTRY` (the English name, `Switzerland` by default) and
`DEPLOYMENT_TIMEZONE` (an IANA name, `Europe/Zurich` by default), which decides when a new day starts. Recreate the
Universal Agent after changing them. A profile for people in another country can say so in its **Instructions**.

## Disabling web search entirely

To remove web search from the platform, set `ENABLE_WEB_SEARCH: False` in the Open-WebUI environment block in
`infra/deployment/templates/docker-compose.yml.j2`, regenerate the compose files, and recreate Open-WebUI. Agents search
only when a profile turns **Web Search** on, so leave it off in every profile, and leave `STAAN_API_KEY` empty. The
`searxng` service can then also be removed from the template if no longer needed; this drops all web-search-related
outbound network requirements.
