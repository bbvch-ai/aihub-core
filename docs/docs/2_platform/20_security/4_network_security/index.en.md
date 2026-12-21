---
title: Network security
---

# Network security

The Swiss AI Hub uses defense-in-depth network security. Multiple independent layers protect the platform, its data, and
its users.

All internal services (Swiss AI Hub API, Web UI, LiteLLM Proxy, databases) run in isolated Docker containers on private
networks. The Traefik reverse proxy is the only component accessible from the internet, accepting public traffic on
ports 80 and 443.

Traefik routes requests to the correct internal service. Backend services remain isolated and never get exposed directly
to the public internet.

```
Internet
    ↓
[Firewall/NSG]
    ↓ (ports 80, 443)
[VM Public IP]
    ↓
[Traefik Reverse Proxy]
    ↓
[Docker Internal Network]
    ├── Swiss AI Hub API
    ├── Web UI
    ├── LiteLLM Proxy
    ├── Database Services
    └── Background Workers
         ↓
    (Outbound to External Services)
         ├── LLM Providers (Swiss LLM Cloud, or local vLLM for GPU deployments)
         ├── Authentication (Microsoft Entra ID, Azure AD)
         ├── Jina AI (Web Search & Embeddings)
         └── Customer APIs (SharePoint, Confluence, Custom REST APIs)
```

## Security layers

Security applies at every stage of a request, from network edge to application logic.

### Network firewall (NSG)

The Network Security Group (NSG) or firewall enforces a default deny policy. Only ports 80 (HTTP) and 443 (HTTPS) are
accessible from the public internet. All other ports are blocked. You can restrict administrative access like SSH to
specific trusted IP ranges.

### Reverse proxy (Traefik)

Traefik serves as the single entry point and secures all incoming connections. It terminates TLS (requiring HTTPS with
TLS 1.2+), automatically provisions and renews certificates via Let's Encrypt, and injects security headers like HSTS
and X-Frame-Options. Rate limiting protects backend services from brute-force and simple DoS attacks. On Docker Compose
deployments a request has 180 s from its first byte to the end of its body (`readTimeout` of the `websecure` entry
point; Traefik's default is 60 s), enough for an upload at the default 50 MB My Files limit at about 0.28 MB/s while
still bounding slow clients. The Kubernetes ingress sets no such bound.

### Authentication (IAM)

Azure AD OAuth2 handles user authentication, integrating with corporate identity. This enables Role-Based Access Control
(RBAC) for fine-grained permissions. API keys authenticate service-to-service communication. Session management with
configurable timeouts protects user sessions.

### Container isolation

Application services run as non-root users in isolated Docker containers with minimal privileges. Container networking
rules prevent direct communication between unrelated services. Resource limits mitigate resource exhaustion attacks.
Images get updated regularly with security patches.

### Network segmentation

The platform uses seven isolated Docker networks (`proxy`, `backend`, `data`, `storage`, `egress`, `code-sandbox`,
`browser`) to enforce the principle of least privilege at the network layer. Services are assigned only to the networks
they require:

- **Internal networks** (`backend`, `data`, `storage`) have no external internet access
- **Egress network** allows outbound internet access only, with Inter-Container Communication (ICC) disabled
- Services needing to reach external websites (e.g., searxng) use the `egress` network without exposing ingress. The
  headless browser has no `egress` of its own: its only way out is `browser-proxy`, which refuses every non-public
  destination
- **Caller-only zones** hold one risky service each, shared only with the services that call it: `code-sandbox` for the
  code-execution sandbox, `browser` for the headless browser that loads the web pages users link (plus its filtering
  proxy). Neither can reach `backend`, `data` or `storage`

See [Network Isolation](../../2_architecture/4_network_isolation/) for detailed network topology and service
assignments.

### Data protection

Presidio automatically detects and anonymizes Personally Identifiable Information (PII) in LLM requests. AI-powered
sensitive information guards scan responses before delivery to users. An audit trail logs all data access and
processing.

## Related documentation

- [Network isolation](../../2_architecture/4_network_isolation/) - Docker network zones and service assignments
- [Network requirements](../../3_deployment_guide/7_network_requirements/) - Firewall rules and connectivity
- [Deployment options](../../3_deployment_guide/1_deployment_options/) - Architecture and hosting strategies
- [Container security](../3_container_security/) - Container isolation and hardening
- [Authentication](../1_authentication/) - Authentication mechanisms
- [Input validation](../2_input_validation/) - Input sanitization and validation
- [Infrastructure layers](../../../1_vision_and_positioning/4_infrastructure_layers/) - Infrastructure component
  overview
