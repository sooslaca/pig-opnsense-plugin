# Certificates, made offline

pig tunnels are TLS. The plugin stores **file paths** and passes them to pig —
it never talks to an ACME service, an online CA or OPNsense's trust store, so
this whole page works with no network.

## What each side needs

| Side | Settings you fill in | What pig does with them |
| --- | --- | --- |
| Hub (`direction = listen`) | `cert_file`, `key_file` | the certificate it presents |
| Hub, for mTLS | `client_ca` | a CA file that client certificates must chain to |
| Client (`direction = connect`) | `ca_file` | the CA the hub's certificate must chain to |
| Client, for mTLS | `client_cert`, `client_key` | its own certificate, presented when asked |
| Client, only for testing | `insecure` | skip verification entirely |

`insecure` is a test switch. In production, use the CA.

The client's `cert_file`/`key_file` belong to the **trust** block, not the TLS
block — `[tunnels.tls]` describes what a *listening* tunnel presents. The
generator puts them in `[tunnels.trust.mtls]` for you.

## One CA, two leaves

Same commands the test harness runs (`tests/run_tests.sh`), with a real
validity period. Run them wherever you like; only the resulting files travel.

```sh
mkdir -p ca
cd ca

# 1. the CA. Four years is generous for an air-gapped network with no
#    revocation channel; keep ca-key.pem off the firewall.
openssl req -x509 -newkey rsa:2048 -nodes -days 1460 \
    -keyout ca-key.pem -out ca.pem -subj "/CN=pig CA"

# 2. the hub leaf. The SAN must match what the client dials: an IP address if
#    the client's peer address is an IP, a DNS name if it is a name.
openssl req -newkey rsa:2048 -nodes \
    -keyout hub-key.pem -out hub.csr -subj "/CN=pig-hub"
printf 'subjectAltName=IP:203.0.113.10\n' >hub.ext
openssl x509 -req -in hub.csr -CA ca.pem -CAkey ca-key.pem \
    -days 825 -CAcreateserial -extfile hub.ext -out hub-cert.pem

# 3. the client leaf, for mTLS in both directions.
openssl req -newkey rsa:2048 -nodes \
    -keyout client-key.pem -out client.csr -subj "/CN=pig-client"
printf 'subjectAltName=IP:203.0.113.20\n' >client.ext
openssl x509 -req -in client.csr -CA ca.pem -CAkey ca-key.pem \
    -days 825 -CAcreateserial -extfile client.ext -out client-cert.pem
```

The `subjectAltName` is what verification checks, **not** the subject's CN. A
leaf signed without a SAN matching the address in the peer's `connect_address`
fails the handshake with a message about the name, and that failure is easy to
misread as a firewall problem.

## Put them on the box

Pick a directory, use the same paths on both ends, then fill the paths into the
tunnels. Keys are not world-readable:

```sh
mkdir -p /usr/local/etc/pig/certs
install -m 0600 -o root -g wheel hub-key.pem   /usr/local/etc/pig/certs/
install -m 0644 -o root -g wheel hub-cert.pem  /usr/local/etc/pig/certs/
install -m 0644 -o root -g wheel ca.pem        /usr/local/etc/pig/certs/
```

pig runs as root, so it can read `0600` keys. In the GUI:

| Field | Value |
| --- | --- |
| `cert_file` | `/usr/local/etc/pig/certs/hub-cert.pem` |
| `key_file` | `/usr/local/etc/pig/certs/hub-key.pem` |
| `client_ca` | `/usr/local/etc/pig/certs/ca.pem` |

On the client: `ca_file` → `ca.pem`, `client_cert` → `client-cert.pem`,
`client_key` → `client-key.pem`.

Check the pair matches before you blame the tunnel — the modulus of a leaf and
its key have to be equal:

```sh
openssl x509 -noout -modulus -in hub-cert.pem  | openssl md5
openssl rsa  -noout -modulus -in hub-key.pem   | openssl md5
openssl verify -CAfile ca.pem hub-cert.pem
```

## If you would rather use the OPNsense trust store

**System → Trust → Authorities** and **Certificates** can hold the same
objects. Create the CA there, issue leaves there, then export each one to a
file and point the tunnel fields at the exported path — the plugin reads files,
not trust-store entries. Generating a CA in the GUI is still offline; only an
ACME-enabled certificate would need a network, and pig does not use one.
