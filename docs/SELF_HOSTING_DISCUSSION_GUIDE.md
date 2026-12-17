# Self-Hosting AnisGuard: A Clear Discussion Guide

## Why this document exists

This document is intended to be shared with another ChatGPT conversation so we
can discuss self-hosting without assuming that a static IP automatically makes
a computer a safe public server.

The current objective is **not** to expose AnisGuard itself to the internet.
AnisGuard is a local desktop application that can inspect repositories and
change local configuration. Its backend should continue listening only on the
local computer.

A sensible first self-hosting objective would be a public AnisGuard website
containing:

- A landing page explaining what AnisGuard does.
- Screenshots and documentation.
- Release notes and SHA-256 checksums.
- Links to the public Windows and Linux downloads.
- Links to the public source repository and issue tracker.

GitHub remains an available option for source code, collaboration and release
downloads. Codeberg could later be used as a mirror. GitLab has not been chosen.

## The complete traffic path

When someone types a domain into a browser, the connection would travel through
several separate systems:

```text
Visitor's browser
        |
        | 1. Looks up the domain in DNS
        v
Public static IP address
        |
        | 2. Reaches the home router on TCP port 80 or 443
        v
Router port-forwarding rule
        |
        | 3. Sends only the permitted traffic to the server
        v
Server firewall
        |
        | 4. Allows the web server to receive the connection
        v
Caddy, nginx, or another web server
        |
        | 5. Serves the static website or proxies an approved service
        v
AnisGuard website / optional Forgejo service
```

Each box has a different job. None of them should be treated as a substitute
for the others.

## 1. The static public IP address

An IP address identifies a network connection on the internet. Residential
connections commonly receive an address that can change. A **static public IP**
is useful because it remains stable, allowing a domain name to keep pointing to
the same destination.

For example:

```text
anisguard.example.com -> 203.0.113.25
```

The example address above is reserved for documentation and is not a real
server address.

A static IP does **not** automatically provide:

- A domain name.
- Encryption.
- A website.
- Authentication.
- Router configuration.
- Firewall protection.
- Backups.
- Protection from scans, bots or denial-of-service traffic.

It only provides a stable internet address.

Before hosting, the internet provider should confirm:

1. The address is genuinely public and static.
2. The connection is not behind carrier-grade NAT, commonly called CGNAT.
3. Inbound TCP ports 80 and 443 are permitted.
4. Running a small public website does not violate the service agreement.
5. There are no unusually restrictive upload or traffic limits.

Do not publish the real static IP in a planning document or public repository.
Once the domain is active, the IP will necessarily be discoverable through DNS,
but there is no reason to spread it around beforehand.

## 2. The domain name

A domain is the human-readable address, such as:

```text
anisguard.example
www.anisguard.example
git.anisguard.example
```

The domain is purchased from a registrar. The registrar and the DNS provider
may be the same company, but they do not have to be.

Useful subdomains could eventually separate services:

```text
www.example.com      Public landing page
docs.example.com     Documentation
git.example.com      Optional self-hosted Forgejo
status.example.com   Optional status page
```

Separating important applications by subdomain is generally clearer and safer
than placing unrelated applications under paths such as
`example.com/git/` and `example.com/admin/`.

At first, only one hostname is necessary. Extra services should not be created
until there is a real reason for them.

## 3. DNS and the A record

DNS is the internet's address book. It translates a domain name into an IP
address.

For an IPv4 static address, the relevant record is an **A record**:

```text
Type: A
Name: www
Value: the public static IPv4 address
TTL: 300 or the provider's default while testing
```

This means:

```text
www.example.com -> public IPv4 address
```

An **AAAA record** performs the equivalent job for IPv6. An AAAA record should
not be added merely because the form offers one. IPv6 must be deliberately
configured and firewalled because it often routes directly rather than using
IPv4 NAT.

DNS changes are not always immediate. Resolvers cache answers according to the
record's time-to-live, or TTL. During initial setup, a shorter TTL can make
corrections appear sooner. It can be increased later.

DNS does not transmit the website and does not open router ports. It only tells
the visitor which public address to contact.

## 4. The dedicated server or virtual machine

The server is the computer that remains available to answer requests. It could
be:

- A small dedicated desktop or mini PC.
- A virtual machine on a suitable always-on host.
- A rented virtual private server.
- A carefully isolated container host.

For learning at home, a small dedicated Linux machine is often easier to reason
about than mixing public services into the everyday workstation.

The server should have:

- A fixed **private LAN address**, such as `192.168.1.50`, reserved in the
  router.
- A supported Linux distribution receiving security updates.
- A non-administrator account for normal work.
- SSH keys rather than password-only remote administration.
- Enough storage for logs, updates and backups.
- Automatic time synchronization.
- A restart and recovery plan.

The public static IP belongs to the router's internet-facing connection. The
server normally has a separate private address inside the home network. Port
forwarding connects the two.

Using a virtual machine adds a containment boundary and makes snapshots easier,
but it does not remove the need for updates, firewall rules and backups.

The everyday development computer should not be the first public server. A
mistake on a dedicated host is easier to contain and recover from.

## 5. Router port forwarding

Most home routers use Network Address Translation, or NAT. Devices inside the
home can make outgoing connections, but unsolicited incoming connections are
not automatically sent to a particular device.

A port-forwarding rule tells the router where approved incoming traffic should
go:

```text
Internet TCP 80  -> server-private-address TCP 80
Internet TCP 443 -> server-private-address TCP 443
```

Port 80 is conventional HTTP. Port 443 is conventional HTTPS.

For a normal public website, these should be the only initial forwarded ports.
Database ports, AnisGuard port 8488, file shares, desktop-control ports and
administration panels must not be forwarded publicly.

SSH should not automatically be exposed to the entire internet. Administration
can initially be performed from inside the local network. If remote
administration is later required, it should use a deliberately secured method
such as a private VPN, strong key-only SSH with restricted access, or another
reviewed solution.

Port forwarding should target the server's reserved private LAN address. If the
server's LAN address changes, the rule may silently point to the wrong device.

## 6. The firewall

Port forwarding decides where the router sends traffic. The server firewall
independently decides what the server accepts.

A minimal web-server policy is conceptually:

```text
Allow established connections.
Allow local administration from the trusted LAN.
Allow public TCP 80.
Allow public TCP 443.
Deny unsolicited inbound traffic on other ports.
```

On Ubuntu-family systems, `ufw` is a common interface for managing firewall
rules. Rules should be inspected before and after changes. Remote administration
must never be blocked accidentally without having a local recovery path.

A firewall reduces the exposed surface. It does not compensate for an
out-of-date web application, leaked credentials or an unsafe service running
on an allowed port.

The router may also have an IPv6 firewall. IPv4-only rules should not be assumed
to protect IPv6 traffic.

## 7. HTTPS certificates

HTTPS provides two essential properties:

1. The visitor can verify that the server is authorized for the domain.
2. Traffic between the visitor and server is encrypted in transit.

The certificate is issued for the domain name, not merely for the static IP.
This is one reason to obtain and configure the domain before treating the
website as public.

Caddy is worth considering for a first static website because it can:

- Serve a folder of static HTML, CSS and JavaScript.
- Redirect HTTP traffic to HTTPS.
- Request and renew suitable TLS certificates automatically.
- Later reverse-proxy a deliberately approved service.

Automatic certificate management still requires:

- Correct DNS.
- Reachable ports.
- A valid domain.
- Correct system time.
- Safe configuration and file permissions.

Private keys for HTTPS certificates must never be committed to Git or copied
into a public release archive.

## 8. Static website versus reverse proxy

A **static website** consists of files the web server can return directly:

```text
index.html
styles.css
images/
downloads.html
```

There is no public application backend, database or login system. This is the
best first hosting project because it has fewer moving parts.

A **reverse proxy** receives public requests and forwards them to another
application listening privately, for example:

```text
https://git.example.com -> Forgejo on 127.0.0.1:3000
```

The internal application port is not forwarded by the router. Only the reverse
proxy is public.

Reverse proxies are useful, but every proxied application adds authentication,
update, data-storage and security responsibilities. Start with static hosting
and add a service only when its maintenance requirements are understood.

## 9. Why AnisGuard port 8488 must stay private

AnisGuard's local backend can inspect selected project folders, deploy
repository files, adjust editor configuration and invoke local helper scripts.
Its security model assumes a single user operating it on their own machine.

The API token and loopback binding protect the local desktop workflow. They do
not turn the application into a hardened public, multi-user internet service.

Therefore:

```text
Safe:
Browser on the same computer -> http://127.0.0.1:8488

Not safe:
Internet -> router forwarding -> AnisGuard port 8488
```

The public website distributes AnisGuard. It does not run visitors' AnisGuard
operations on the home server.

## 10. Updates

Anything connected to the public internet needs continuing maintenance.

A practical update policy should cover:

- Operating-system security updates.
- Web-server updates.
- Forgejo updates if it is later installed.
- Dependency and container-image updates.
- Router firmware.
- Reviewing configuration changes before restarting services.

Updates should be regular but recoverable. Applying an update without a backup
or rollback method can turn a security improvement into an outage.

If updates are automated, there still needs to be a way to confirm that the
machine restarted successfully and that the website returned.

## 11. Monitoring

Monitoring answers questions such as:

- Is the machine online?
- Is HTTPS working?
- Is the certificate close to expiry?
- Is disk space running out?
- Are there repeated failed login attempts?
- Is the web server producing unusual errors?
- Did an update stop the service?

Monitoring does not need to begin as a large dashboard. A sensible first stage
is:

- A local service-status check.
- Disk-space alerts.
- Web-server error-log review.
- An external HTTPS availability check.
- Certificate-expiry monitoring.

Logs must have retention limits. Unlimited logs can fill the disk and take the
server offline. Logs can also contain IP addresses and other user information,
so they need appropriate access controls and a clear retention purpose.

## 12. Backups

A backup is useful only if it can be restored.

The important data depends on what is hosted:

### Static website

- Website source.
- Web-server configuration.
- Domain and DNS configuration notes.

The website should already exist in Git, so rebuilding it is relatively easy.

### Forgejo, if added later

- Git repositories.
- Database.
- User-uploaded files and release assets.
- Forgejo configuration and secrets.
- SSH host keys where continuity matters.

A reasonable backup model is:

- One working copy.
- One local backup on different storage.
- One encrypted off-site backup.
- Periodic restore tests.

RAID, disk mirroring and virtual-machine snapshots are useful availability
tools, but they are not complete backups. They can reproduce deletion,
corruption or compromise.

Backups should not contain public-readable copies of private Git repositories,
credentials or AnisGuard's local memory.

## 13. Git hosting and website hosting are different decisions

Several separate services are easy to confuse:

| Need | Possible solution |
| --- | --- |
| Public source and contributions | GitHub or Codeberg |
| Windows/Linux package downloads | GitHub Releases or another release store |
| Project identity and documentation | Self-hosted static website |
| Private personal source control | Local Git plus encrypted backup |
| Fully self-hosted Git collaboration | Forgejo |
| Automated tests | GitHub Actions, another hosted CI, or an isolated runner |

The services can be combined, but they do not have to be.

A balanced initial arrangement could be:

```text
GitHub
  - Public source
  - Issues and discussions
  - CI
  - Signed release downloads

Self-hosted AnisGuard website
  - Project identity
  - Screenshots and documentation
  - Checksums
  - Links to GitHub releases

Codeberg, later if desired
  - Community-operated mirror
  - Additional source availability
```

This lets the self-hosted website represent the project without making the home
server the only copy of the source or release files.

## 14. Self-hosted Forgejo

Forgejo is a self-hostable Git collaboration service. It can provide:

- Git repositories.
- User accounts and permissions.
- Issues and pull requests.
- Web-based code browsing.
- Releases.
- Optional automation through Forgejo Actions and runners.

It is a larger responsibility than a static website because its database and
repositories become valuable state.

If it is eventually installed:

- Give it a dedicated subdomain.
- Disable public registration initially.
- Run it as an unprivileged service or container.
- Put it behind reviewed HTTPS configuration.
- Back up its repositories, database and configuration together.
- Test restoration before treating it as the source of truth.
- Keep administrative access separate from ordinary user accounts.
- Update it promptly when security releases are published.

Do not run untrusted pull-request CI directly on the everyday computer or
inside the trusted home network. A CI runner executes repository code. A later
self-hosted runner should live inside a disposable or strongly isolated
environment with no access to personal files, AnisGuard memory or credentials.

## 15. A staged hands-on learning plan

The project should be built in small stages so every layer can be understood
and tested before the next one is exposed.

### Stage 1: Local static website

1. Create a small landing page.
2. Serve it only on the local machine.
3. Open it from another device on the home network.
4. Learn where the files, configuration and logs live.

No router ports are opened at this stage.

### Stage 2: Dedicated host

1. Prepare a dedicated Linux machine or VM.
2. Reserve its private LAN address in the router.
3. Install the static website there.
4. Configure its firewall.
5. Confirm local-network access and recovery after reboot.

### Stage 3: Domain and HTTPS

1. Obtain the domain.
2. Create the DNS A record.
3. Forward only TCP 80 and 443 to the dedicated server.
4. Enable HTTPS through the web server.
5. Confirm HTTP redirects to HTTPS.
6. Test from a phone using mobile data, not the home Wi-Fi.

### Stage 4: Reliability

1. Configure updates.
2. Add disk and uptime monitoring.
3. Configure bounded logs.
4. Back up the website and server configuration.
5. Perform a restore test.

### Stage 5: Public AnisGuard presentation

1. Add screenshots and plain-language documentation.
2. Publish checksums.
3. Link to separately hosted release downloads.
4. Add a security-reporting contact.
5. Publish a privacy statement if logs or analytics are collected.

### Stage 6: Optional Forgejo experiment

1. Install Forgejo privately on the LAN first.
2. Learn its backup and restore process.
3. Put it on a dedicated subdomain only after review.
4. Keep GitHub or Codeberg as an off-site mirror while learning.

### Stage 7: Optional isolated CI runner

Only attempt this after understanding that CI executes code automatically.
Use a separate VM or machine with restricted credentials and no access to the
personal workstation or home file shares.

## 16. Decisions to make before implementation

The other ChatGPT conversation should help answer these questions before
issuing installation commands:

1. Is the first goal only a static project website?
2. What dedicated machine or VM will host it?
3. Is the static IP IPv4, IPv6 or both?
4. Does the ISP allow inbound ports 80 and 443?
5. What router model is involved?
6. What Linux distribution will be used on the server?
7. What domain name and registrar are being considered?
8. Should downloads live on GitHub Releases rather than the home connection?
9. What off-site backup location will be used?
10. Who should be able to administer the server remotely?
11. Is Forgejo a later learning project rather than an immediate requirement?
12. What is the recovery plan if the server fails during an update?

Commands should be tailored only after these facts are known. Generic commands
that alter router, firewall or SSH access without knowing the actual setup are
not a safe implementation plan.

## 17. Suggested prompt for the other ChatGPT conversation

Copy this document into the conversation and add:

> I want to learn this hands-on, one controlled stage at a time. Start by
> checking my assumptions and helping me choose only the first stage. Do not
> give me commands that expose ports, alter my router, install a public service
> or change firewall/SSH access until we have identified my server machine,
> operating system, router, ISP restrictions, domain plan, backup plan and
> recovery access. Keep AnisGuard's localhost backend private. Clearly separate
> source hosting, release downloads, the public website, Git collaboration and
> CI because they are different systems.

## Official references

- GitHub releases:
  <https://docs.github.com/en/repositories/releasing-projects-on-github/about-releases>
- Codeberg getting started:
  <https://docs.codeberg.org/getting-started/>
- Forgejo installation:
  <https://forgejo.org/docs/latest/admin/installation/>
- Forgejo reverse proxies:
  <https://forgejo.org/docs/latest/admin/setup/reverse-proxy/>
- Caddy automatic HTTPS:
  <https://caddyserver.com/docs/automatic-https>
- Caddy reverse proxy:
  <https://caddyserver.com/docs/caddyfile/directives/reverse_proxy>
