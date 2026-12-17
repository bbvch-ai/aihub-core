---
title: Tenant branding
description: How a tenant shows the AI Hub under its own logo, favicon, colours, font and title, what the defaults are, and what cannot be branded.
---

# Tenant branding

Each tenant can present the AI Hub under its own brand. A system administrator sets the branding per tenant, and every
member of the tenant sees it as soon as they open the tenant. A tenant that sets nothing looks exactly like the platform
default, so no tenant has to configure anything.

## What can be branded

| Setting        | Where it shows                                                                                             | Default                     |
| -------------- | ---------------------------------------------------------------------------------------------------------- | --------------------------- |
| App title      | Browser tab, the logo's alternative text, the welcome line on the login page and on the Home dashboard     | Swiss AI Hub                |
| Logo           | Top bar of the admin interface, login page, Keycloak's sign-in page                                        | The AI Hub logo             |
| Favicon        | Browser tab                                                                                                | The AI Hub icon             |
| Primary colour | Buttons, links, the active navigation item, the Sign in button on Keycloak's sign-in page                  | Black (dark mode: white)    |
| Accent colour  | Selected items in lists and menus, the left panel of the login page, the stripe on Keycloak's sign-in form | Black                       |
| Font           | All text of the interface                                                                                  | The platform's system fonts |

- **Colours** are hex values such as `#0055aa`. The interface derives lighter and darker shades from them for hover
  states and dark mode, and picks white or black text on top, whichever reads better.
- **The font** is a name only, for example `Source Sans 3`. It is used where the font is installed on the user's device,
  which is common for a company font on managed machines, and the platform fonts take over elsewhere. Font files cannot
  be uploaded, and fonts are never loaded from an external service.
- **The logo** shows in light and dark mode alike, so pick one that reads on both backgrounds, for example one with its
  own background colour. It is a PNG, JPEG or WebP file of at most 512 KB. **The favicon** is a PNG or ICO file of at
  most 128 KB. SVG files are refused, because an SVG opened from the hub's own address could run scripts.

## Which branding a page shows

- **Inside a tenant**, every page shows that tenant's branding. Switching tenant switches the branding without a reload.
- **Before login** (the login page, the tenant selection) no tenant is known yet, so these pages show the instance's own
  branding: the branding of the startup tenant (`AIHUB_STARTUP_TENANT_ID`). On an instance that runs a single customer,
  that is the customer's brand. On a shared instance it is the operator's brand, never one of the customers'. A tenant
  login link sends its users straight to their identity provider, so they do not see the login page at all.
- **Error pages**, such as an address that does not exist, show the branding of the tenant in the address, also when the
  address is opened directly, for example from a bookmark or a link. An address without a tenant the user belongs to
  keeps the branding of the page the user came from, or shows the instance's own when it is opened directly.
- **Once the instance itself is branded**, the login page no longer links to bbv.
- **Keycloak's sign-in page**, the username and password form, shows the instance's branding as well: its logo, the
  primary colour on the Sign in button and the accent colour as a stripe on top of the form. Keycloak cannot read the
  branding, so the page loads it from the hub as a stylesheet (`/api/v1/branding/default/keycloak.css`), and a change
  shows there within a minute. The page does not wait for the hub: if the hub answers slowly, the page shows the default
  look until the branding arrives, and if it cannot be reached, the page keeps the default look. Its browser tab says
  only "Sign in", whatever the branding, because Keycloak takes the tab title from its realm. All of this needs the AI
  Hub's own Keycloak theme, which Docker Compose deployments mount; Kubernetes deployments do not ship it yet. Keycloak
  reads the theme's texts, such as that tab title, only when it starts, so a Docker Compose deployment restarts Keycloak
  by itself whenever an update changes the theme.

## What cannot be branded

- **The chat.** The chat runs in OpenWebUI, whose licence restricts rebranding and whose name and logo are set once per
  instance, not per tenant.
- **Keycloak's emails and the rest of its look.** Invitations and password reset mails come from Keycloak, which uses
  one realm for all tenants, so a tenant's own branding never reaches Keycloak. Its sign-in page takes only the
  instance's logo and colours, not its title, font or favicon.
- **The system administration interface.** It belongs to the platform, not to a tenant, and keeps the default look.

## Setting the branding

A system administrator brands a tenant in the system administration interface at `https://sysadmin.<domain>`: open the
tenant and switch to its **Branding** tab.

- **App title** is a text field. Leave it empty to use the default.
- **Font** suggests fonts found on nearly every Windows and Mac, and takes the name of any other font too, such as a
  company font installed on managed machines. If the font is not installed on your own device, the page says so, because
  the preview then shows the platform font. Leave it empty to use the default.
- **Primary colour** and **Accent colour** take a colour from the picker (the square in front of the field) or a hex
  value typed into the field. **Use default** clears one.
- **Logo** and **Favicon** take an image from your computer, and **Use default** brings back the default image. A file
  of the wrong type or size is turned down as soon as you choose it.
- The **preview** next to the form shows the tenant's interface and its login page with your changes, in the light or
  dark mode the system administration interface is in. The login page part matters only for the startup tenant, whose
  branding is the instance's own.
- Nothing is stored before **Save**, images included. **Discard changes** goes back to what is saved, and **Reset to
  platform default** clears every field and image.

Like the tenant's roles and users, the page needs your account to be a member of the tenant's Keycloak group. Otherwise
it says so instead of showing the form.

Members see a change the next time their interface reloads the branding, at the latest after five minutes. A browser tab
that already showed the old branding shows it for a moment before the new one replaces it. Deleting a tenant deletes its
branding and images.

### Through the API

Scripts and deployments can set the same values through the system administration API at
`https://sysadmin.<domain>/api/v1`, with the access token of a login that holds the `AIHubSysAdmin` role, or with the
platform's `SUPERUSER_TOKEN`. An [API token](../../18_api/5_api_tokens/) a user generated is refused there, even a
system administrator's, because it never carries that role.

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

Every call answers with the tenant's whole branding.
