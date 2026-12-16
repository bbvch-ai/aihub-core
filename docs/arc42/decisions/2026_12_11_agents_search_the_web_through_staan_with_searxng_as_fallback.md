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

The key is a deployment setting (`StaanSettings`, environment only), not a profile field: the contract belongs to the
deployment, and a profile field would put the key in front of every agent administrator.

### SearXNG answers when Staan cannot

On `StaanUnavailableError` the same queries go to SearXNG, all of them even when only one of a search's queries
failed: the answers Staan gave for the others are not kept, so one search never mixes both providers' rankings. The reason joins `WebSearchedEvent.unresponsive_engines` as
`staan: <reason>`, so the trace and our UI say why, and `WebSearchedEvent.notice` carries one general sentence in the
user's language: the premium search is temporarily unavailable and results come from the standard search. The OpenWebUI
pipe shows it as the search's last status. The sentence names no provider and no error; the reason stays in the trace
and the logs.

### Staan's page content instead of the browser

A Staan hit with page content is not opened again. Its markdown is cut to the search's per-page share of
`PAGES_CHARACTER_BUDGET` the way a fetched page is (`FetchedWebPage.within`), so the 1 MB NATS limit holds. Only hits
without content, and every SearXNG hit, go through `WebPageFetcher`, `RequestGuard` and `browser-proxy` as before.

### The market follows the language

Staan ranks for `fr-fr` when it is told no market. The profile's `language` picks the market (`de-de`, `en-gb`,
`fr-fr`); `auto` uses the user's locale. Italian has no market: Italian queries searched for `fr-fr` brought French
sites (weather for Lugano from French weather portals), while `en-gb` brought Swiss and neutral ones (MeteoSwiss, Ticino
news), so Italian uses `en-gb`. Neither returns Italian-language pages reliably, so Italian-speaking users get few
results in their language.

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
  only; Staan has no parameters for them. Staan also returns ten hits per query at most (it refuses any other
  `count`), so a profile keeping more than ten gets ten per query from Staan.
- **Kubernetes deployments** need the key from their secret store and an egress path to `api.staan.ai`; the compose
  files cover Docker deployments only.
