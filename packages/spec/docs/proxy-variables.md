# The executor's proxy variables

On a host whose only way out is a forward proxy, the executor that deploys a release sets the
proxy on the services that need it, from its own host's configuration. A release never sets
these names: they are in `refusedEnvironmentNames` of the resolved deployment
(`resolved-deployment.schema.json`). This page says which names are reserved and how every
reader reads `NO_PROXY`, so that an executor which writes the value and the app which reads it
accept and refuse the same entries.

## The reserved names

`refusedEnvironmentNames` reserves eight proxy names: `HTTPS_PROXY`, `HTTP_PROXY`, `NO_PROXY`
and `ALL_PROXY`, and their lowercase spellings `https_proxy`, `http_proxy`, `no_proxy` and
`all_proxy`. Many programs read the lowercase spellings, often in preference to the uppercase
ones, and on Windows a variable's name ignores case. The resolved deployment's name pattern
already keeps a lowercase name out of a document. The lowercase entries are there for an
executor that takes a variable name from anywhere else, such as an app's environment schema or
an operator's job: it refuses all eight names, whatever the source.

A reader of these variables reads the uppercase spellings it needs, and only those.

## `NO_PROXY`

`NO_PROXY` names the destinations a request reaches directly, beside the proxy `HTTPS_PROXY`
names. It is a list of entries separated by commas. Spaces and tabs around an entry are
ignored, an empty entry is skipped, and letters are read without regard to case. Each entry is
one of these:

1. **`*`**, alone: every destination.
2. **A host name**: labels of letters, digits, `-` and `_`, separated by dots. A label does not
   start or end with `-`, and the last label is not all digits. A leading `.` or `*.` and a
   trailing `.` are allowed and change nothing. It matches that name and every name under it,
   at a label boundary: `example.test` matches `example.test` and `api.example.test`, never
   `badexample.test`.
3. **An IPv4 address or network**, the network in CIDR form: `10.1.2.3`, `10.0.0.0/8`.
4. **An IPv6 address or network**, bare or in brackets: `fd00::1`, `fd00::/8`, `[fd00::1]`.

Every form but `*` may be followed by `:port`, a decimal port from 1 to 65535; the entry then
matches that port only. An IPv6 address or network with a port is written in brackets:
`[fd00::/8]:443`. Brackets are for IPv6 alone, and an IPv6 zone (`%eth0`) is not part of an
entry.

An address or a network matches only a destination written as an IP address. A host name is
never resolved to match one, and a host name entry never matches an IP address. A reader may
keep further destinations off the proxy, such as its own loopback, which no proxy can reach.

Any other entry is refused, and the refusal names the entry and its position. The usual
mistakes are a value copied from another tool: `<local>` (a token of the Windows proxy
settings), `10.*` or `10.0` (a prefix of addresses: write the network, `10.0.0.0/8`), or a URL.

### Examples

Every reader of `NO_PROXY` runs these. A reader's tests copy them, naming this section.
`accepted` and `refused` are single entries. Each `matches` case is
`[entry, destination host, destination port, whether the entry matches]`.

```json
{
  "accepted": [
    "*",
    "example.test",
    ".example.test",
    "*.example.test",
    "example.test.",
    "API.Example.Test",
    "host_1.example.test",
    "localhost",
    "example.test:8443",
    "10.1.2.3",
    "10.0.0.0/8",
    "10.0.0.0/8:443",
    "fd00::1",
    "fd00::/8",
    "[fd00::1]",
    "[fd00::/8]:443",
    " example.test "
  ],
  "refused": [
    "<local>",
    "10.*",
    "10.0",
    "192.168.1",
    ".",
    "*.",
    "exa mple.test",
    "a..b",
    "-",
    "-example.test",
    "example-.test",
    "example.test:0",
    "example.test:65536",
    "example.test:",
    "[example.test]:443",
    "[10.0.0.1]:443",
    "*.*.example.test",
    "*example.test",
    "*:443",
    "example.test/24",
    "10.0.0.1/33",
    "fe80::1%eth0",
    "http://proxy.example.test"
  ],
  "matches": [
    ["*", "api.example.test", 443, true],
    ["example.test", "example.test", 443, true],
    ["example.test", "api.example.test", 443, true],
    [".example.test", "api.example.test", 443, true],
    ["*.example.test", "api.example.test", 443, true],
    ["example.test", "badexample.test", 443, false],
    ["ample.test", "api.example.test", 443, false],
    ["example.test:443", "api.example.test", 443, true],
    ["example.test:8443", "api.example.test", 443, false],
    ["10.0.0.0/8", "10.1.2.3", 443, true],
    ["10.1.2.3", "10.1.2.3", 443, true],
    ["10.0.0.0/8:443", "10.1.2.3", 8443, false],
    ["10.0.0.0/8", "api.example.test", 443, false],
    ["fd00::/8", "fd00::1", 443, true],
    ["[fd00::/8]:443", "fd00::1", 443, true],
    ["[fd00::/8]:443", "fd00::1", 8443, false]
  ]
}
```
