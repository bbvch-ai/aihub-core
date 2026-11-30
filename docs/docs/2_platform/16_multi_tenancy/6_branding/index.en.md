---
title: Tenant branding
description: How a tenant shows the AI Hub under its own logo, favicon, colours, font and title, what the defaults are, and what cannot be branded.
---

# Tenant branding

Each tenant can present the AI Hub under its own brand. A system administrator sets the branding per tenant, and every
member of the tenant sees it as soon as they open the tenant. A tenant that sets nothing looks exactly like the platform
default, so no tenant has to configure anything.

## What can be branded

| Setting        | Where it shows                                                               | Default                     |
| -------------- | ---------------------------------------------------------------------------- | --------------------------- |
| App title      | Browser tab, the logo's alternative text, the welcome line on the login page | Swiss AI Hub                |
| Logo           | Top bar of the admin interface, login page                                   | The AI Hub logo             |
| Favicon        | Browser tab                                                                  | The AI Hub icon             |
| Primary colour | Buttons, links, the active navigation item                                   | Black (dark mode: white)    |
| Accent colour  | Selected items in lists and menus, the left panel of the login page          | Black                       |
| Font           | All text of the interface                                                    | The platform's system fonts |

- **Colours** are hex values such as `#0055aa`. The interface derives lighter and darker shades from them for hover
  states and dark mode, and picks white or black text on top, whichever reads better.
- **The font** is a name only, for example `Source Sans 3`. It is used where the font is installed on the user's device,
  which is common for a company font on managed machines, and the platform fonts take over elsewhere. Font files cannot
  be uploaded, and fonts are never loaded from an external service.
- **The logo** is a PNG, JPEG or WebP file of at most 512 KB. **The favicon** is a PNG or ICO file of at most 128 KB.
  SVG files are refused, because an SVG opened from the hub's own address could run scripts.

## Which branding a page shows

- **Inside a tenant**, every page shows that tenant's branding. Switching tenant switches the branding without a reload.
- **Before login** (the login page, the tenant selection) no tenant is known yet, so these pages show the instance's own
  branding: the branding of the startup tenant (`AIHUB_STARTUP_TENANT_ID`). On an instance that runs a single customer,
  that is the customer's brand. On a shared instance it is the operator's brand, never one of the customers'. A tenant
  login link sends its users straight to their identity provider, so they do not see the login page at all.
- **Once the instance itself is branded**, the login page no longer links to bbv.

## What cannot be branded

- **The chat.** The chat runs in OpenWebUI, whose licence restricts rebranding and whose name and logo are set once per
  instance, not per tenant.
- **Keycloak's pages and emails.** The username and password page, invitations and password reset mails come from
  Keycloak, which uses one realm for all tenants.
- **The system administration interface.** It belongs to the platform, not to a tenant, and keeps the default look.

## Setting the branding

Until the system administration interface has a page for it (#1003), a system administrator sets the branding through
the system administration API at `https://sysadmin.<domain>/api/v1`, with the bearer token of an account that holds the
`AIHubSysAdmin` role.

Set the title, colours and font. Fields you leave out keep their value, and a field sent as `null` returns to the
default:

```bash
curl -X PATCH "https://sysadmin.<domain>/api/v1/admin/tenants/<tenant-id>/branding" \
  -H "Authorization: Bearer $TOKEN" -H "Content-Type: application/json" \
  -d '{"app_title": "Acme AI", "primary_color": "#0055aa", "accent_color": "#ffb000", "font_family": null}'
```

Upload the logo or the favicon, and remove one to show the default again:

```bash
curl -X PUT "https://sysadmin.<domain>/api/v1/admin/tenants/<tenant-id>/branding/logo" \
  -H "Authorization: Bearer $TOKEN" -F "file=@acme-logo.png"

curl -X DELETE "https://sysadmin.<domain>/api/v1/admin/tenants/<tenant-id>/branding/favicon" \
  -H "Authorization: Bearer $TOKEN"
```

Every call answers with the tenant's whole branding. Members see a change the next time their interface reloads the
branding, at the latest after five minutes. Deleting a tenant deletes its branding and images.
