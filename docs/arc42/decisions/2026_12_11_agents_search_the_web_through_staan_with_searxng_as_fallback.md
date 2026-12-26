# Agents Search the Web Through Staan, With SearXNG as Fallback

## Context

Agents search the web through the platform's SearXNG (ADR `2026_11_25_agents_search_the_web_through_searxng`). SearXNG
scrapes the result pages of public engines, which refuse it whenever they see too many requests from one address: a
CAPTCHA, a rate limit, or a page layout that changed. On a shared deployment that happens daily, and a search then
returns few or no hits. The best hits are read whole through the Playwright browser, which adds several seconds per
search and fails on pages that block headless browsers.

Staan (`api.staan.ai`) is a European search API run by Qwant and Ecosia on their own index. It is paid per request, has
an API contract instead of scraped pages, and returns the main content of each hit as markdown when asked. It has
markets for French, German and English only.

## Decision Drivers

- **Searches answer.** A search should not depend on public engines tolerating the platform's address.
- **The paid provider is optional.** A deployment without a contract keeps searching exactly as before.
- **An outage of the paid provider is not an outage of web search.** SearXNG stays deployed and takes over.
- **The user knows when results are weaker**, without the chat naming a vendor or an error.
- **The key stays a secret.** It never reaches a profile, an event, a log line or the Admin UI.
- **Agents still have no internet access of their own.**

## Decision

### Staan when a key is set, SearXNG otherwise

Core's `StaanClient` asks `GET /v2/search/web` with `extra_snippets` and `full_content=markdown`, one request per query,
and maps every failure (no key, the service unreachable, any error status such as a refused key or spent credit) to
`StaanUnavailableError`. `WebSearchHits` in the web search capability asks Staan when `STAAN_API_KEY` is set and SearXNG
when it is not. The hits of all queries are taken in turns and each site is kept once, as for SearXNG.

`STAAN_TIMEOUT` limits the whole request. httpx applies its timeout to each phase of a request, so an answer that
arrived slowly could take far longer than the setting said; a request over the limit is now a failure like any other.

The key is a deployment setting (`StaanSettings`, environment only), not a profile field: the contract belongs to the
deployment, and a profile field would put the key in front of every agent administrator.

### SearXNG answers when Staan cannot

A query that ends in `StaanUnavailableError` goes to SearXNG. The other queries of the same search keep what Staan
answered. The reason joins `WebSearchedEvent.unresponsive_engines` as `staan: <reason>`, so the trace and our UI say
why. When Staan answered none of the queries, `WebSearchedEvent.notice` carries one general sentence in the user's
language: the premium search is temporarily unavailable and results come from the standard search. The OpenWebUI pipe
shows it as the search's last status. The sentence names no provider and no error; the reason stays in the trace and the
logs. When only some queries failed there is no notice, since most of the answer still rests on Staan. Nor is there one
when SearXNG answered none either: the model is told which queries failed. SearXNG answering without hits while engines
refused counts as failed, because it reports a block that way instead of with an error.

At first every query of the search was repeated on SearXNG when one failed, so that one search never mixed both
providers' rankings (changed 2026-12-23). That threw away answers that were good and paid for, whenever one of three
requests was slow. The rankings are not weighed against each other now either: each query's ranking comes from one
provider, and the queries are taken in turns, as they are within one provider. When SearXNG cannot answer the failed
queries, the search ends with Staan's answers alone, and the model is told which queries failed, so it does not say that
nothing exists; it fails only when neither provider answered anything. SearXNG's answers are kept one by one in the same
way.

### Staan's page content instead of the browser

A Staan hit with page content is not opened again. Its markdown is cut to the search's per-page share of
`PAGES_CHARACTER_BUDGET` the way a fetched page is (`FetchedWebPage.within`), so the 1 MB NATS limit holds. Only hits
without content, and every SearXNG hit, go through `WebPageFetcher`, `RequestGuard` and `browser-proxy` as before.

### Staan's passages for the hits not read whole

Staan sends up to three passages of each page that match the query, best first. A hit that is not read whole reaches the
model with them, marked as excerpts of the page, instead of with its snippet of a sentence or two. A hit without
passages, which every SearXNG hit is, keeps its snippet.

### A search fits the result the tool loop hands on

The model searches through a tool, and the tool loop cuts every result at `max_result_tokens` (4,000). A search was
sized by characters alone, three pages of up to 10,000 each and then the rest, so the cut took the last hits, every
passage and the rule for citing: with the default settings the model saw 33 of 50 hits, and 16 of 50 answers cited a
source. `WebSearchBlock` now fits the hits to that limit. Each gets the same share, and what a short one leaves goes to
the longer ones (`SearchHitText.sharing`). A page that was cut or does not fit its share gives its matching passages
first and then its start. All hits then reach the model, and 45 of 50 answers cite; the facts in the answers stayed
about the same. When a profile keeps more hits than there is room for, the last ones are left out of the sources too. No
page can take the room of the others: a text counts as long as it is once escaped, a title is cut at 200 characters, and
a hit whose address is longer than 1,000 is left out.

Raising the limit for searches was left out: a search would then cost up to three times the prompt, and one answer may
search several times.

### The publication date where Staan knows it

Staan dates about two thirds of its hits. The date reaches the model as `published_at` in the head of the result, and is
left out for the others. The prompt says that the other dates there tell when the search ran, not how old the page is,
so an undated page does not read as new.

### The market follows the language

Staan ranks for `fr-fr` when it is told no market. The profile's `language` picks the market (`de-de`, `en-gb`,
`fr-fr`); `auto` uses the user's locale. Italian has no market: Italian queries searched for `fr-fr` brought French
sites (weather for Lugano from French weather portals), while `en-gb` brought Swiss and neutral ones (MeteoSwiss, Ticino
news), so Italian uses `en-gb`. Neither returns Italian-language pages reliably, so Italian-speaking users get few
results in their language.

### The deployment says which country and day it is

A language is not a country: Staan has no Swiss market, and for a German query it ranks German pages first unless the
query says "Schweiz". The model writes the queries and knew neither the country nor the date, so it took the country
from the question's language and added the years its training ended in. It even gave the fire brigade's number to people
asking in Italian for an ambulance. `DEPLOYMENT_COUNTRY` and `DEPLOYMENT_TIMEZONE` (Switzerland and Europe/Zurich by
default) now reach the Universal Agent's system prompt in every run, with and without web search, and the search tool
asks for the country in a query whose answer depends on it, and for no year unless the user wrote one or means another
year than this. A profile whose instructions name another country is searched for that one. That is guidance, not a
guarantee: some models still add the current year to some queries. No code removes it, because only the model knows
whether the user meant one ("the next sports holidays").

### Out through `browser-proxy`

The Universal Agent, the one blueprint offering web search, gets `STAAN_PROXY_URL` set to `browser-proxy`, the Squid
proxy that is already the browser's only way out and refuses addresses that are not public. The agent stays on internal
networks only. Agents run outside Docker in development call Staan directly.

## Consequences

- **Queries reach Staan.** Like the engines SearXNG asks, Staan sees the queries the model wrote, without the user's
  identity. The provider is now one company under a contract rather than several public engines.
- **Cost per search.** Each query of a search is one paid request (a search sends at most three). Credit running out
  shows as a fallback to SearXNG, not as a failure.
- **Two paths to keep working.** SearXNG stays deployed, configured and tested, though it now serves only fallbacks and
  deployments without a key.
- **Profile settings that only SearXNG reads.** `engines`, `safe_search` and `time_range` apply to SearXNG searches
  only; Staan has no parameters for them. Staan also returns ten hits per query at most (it refuses any other `count`),
  so a profile keeping more than ten gets ten per query from Staan.
- **Kubernetes deployments** need the key from their secret store and an egress path to `api.staan.ai`; the compose
  files cover Docker deployments only.
