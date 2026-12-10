<#-- Keycloak's base theme-resources.ftl, except that the theme's own stylesheets are followed by AI Hub's
     stylesheet of the instance's branding (logo, Sign in button, card stripe). Keycloak cannot read the branding,
     and theme.properties can only name stylesheets inside the theme, so the link goes where every page renders
     its stylesheets. Compare the macros with Keycloak's copy (theme/base/login/theme-resources.ftl) on upgrades. -->
<#macro renderStyles resources pathPrefix>
    <#list resources as resource>
        <link href="${pathPrefix}/${resource.path}" rel="stylesheet"<#if resource.media?has_content> media="${resource.media}"</#if><#if resource.integrity?has_content> integrity="${resource.integrity}"</#if><#if resource.crossorigin?has_content> crossorigin="${resource.crossorigin}"</#if> />
    </#list>
    <#assign realmName = (realm.name)!"">
    <#assign aihubUrl = properties["aihubUrl." + realmName]!properties.aihubUrl!"">
    <#-- An unset AIHUB_FRONTEND_ORIGIN leaves "${env.AIHUB_FRONTEND_ORIGIN}" unresolved, which is no address. -->
    <#if pathPrefix == ((url.resourcesPath)!"") && aihubUrl?starts_with("http")>
        <#-- Loaded as "print" and switched on once it arrives, so the page never waits for the hub: Traefik sets no
             response timeout, and a hub that hangs would otherwise leave every app's sign-in page blank. -->
        <link href="${aihubUrl}/api/v1/branding/default/keycloak.css" rel="stylesheet" media="print" onload="this.onload=null;this.media='all'" />
    </#if>
</#macro>

<#macro renderScripts resources pathPrefix defaultScriptType="">
    <#list resources as resource>
        <script src="${pathPrefix}/${resource.path}"<#if resource.type?has_content> type="${resource.type}"<#elseif defaultScriptType?has_content> type="${defaultScriptType}"</#if><#if resource.integrity?has_content> integrity="${resource.integrity}"</#if><#if resource.crossorigin?has_content> crossorigin="${resource.crossorigin}"</#if><#if resource.hasDefer()> defer</#if><#if resource.hasAsync()> async</#if><#if resource.blocking?has_content> blocking="${resource.blocking}"</#if>></script>
    </#list>
</#macro>

<#macro renderFavicons resources pathPrefix>
    <#list resources as resource>
        <link rel="${resource.rel!"icon"}"<#if resource.type?has_content> type="${resource.type}"</#if> href="${pathPrefix}/${resource.path}"<#if resource.media?has_content> media="${resource.media}"</#if> />
    </#list>
</#macro>
