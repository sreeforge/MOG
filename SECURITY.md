# Security and privacy

This preview is an offline simulator for invented inputs. There are no supported production releases. Do not connect it to live equipment or use its output for operational decisions.

Please [report vulnerabilities privately on GitHub](https://github.com/sreeforge/MOG/security/advisories/new). Include the revision, impact and smallest synthetic reproducer. Never attach credentials, household data or infrastructure details. If private intake is unavailable, keep sensitive details private until a verified alternate channel is available.

## LF Energy studies

Use [verified synthetic studies](docs/lfe.md) in isolated, disposable environments. The acquisition command downloads public dependencies. Treat all third-party code as untrusted and review its origin, license and update history before use. Keep caches, images, private journals, signatures, trust material, cluster captures and research outside the checkout. A matching digest is a consistency check against the approved source tree.

The [Kubernetes workflow](docs/lfe-kubernetes.md) requires a separately operated release path. Verify actual admission, effective permissions, node and network isolation and evidence provenance. Review the [control boundaries](docs/lfe-controls.md) before any use. No regulatory compliance determination is provided.

## Browser lab boundary

The optional browser command provides a plaintext loopback development listener with one synthetic identity. Every local user or process that can reach it can obtain that identity. Run only on a trusted single-user machine with an owner-only database directory. Keep the database, journals, cookies and exports outside the repository. Avoid shared directories, published ports, proxies, tunnels and real site input. Use the CLI instead on machines where this boundary is unsuitable.

The hosted WSGI interface depends on an independently trusted host assigning the authenticated subject. Never copy client-supplied identity headers into trusted context. No production identity provider, delegation verifier, protected audit collector, TLS termination or compliance certification is included. See the [architecture boundaries](docs/architecture.md).

## Threats that guide future work

| Risk | Required evidence before enabling peer work |
|---|---|
| An unauthorized neighbor submits work | Verify both peers with mutual TLS, then independently check a revocable, locally issued grant. Test incorrect identities and withdrawal. |
| Someone records traffic for future decryption | Evaluate standardized hybrid TLS key establishment. Confirm the negotiated group and reject downgrades. Validate certificate authentication separately. |
| A peer retries, disappears or returns a false result | Show durable accounting, conflict detection, independent verification and safe recovery after restart. |
| A study reveals household activity | Keep raw measurements local, minimize disclosures and test what a recipient can infer. |
| A community service goes down | Preserve useful local work without an external account, coordinator or reachable peer. |

These are design requirements. The simulator has no peer listener, transport security, real identity or durable authorization layer. Its repeatability digest is not an authentication mechanism.
