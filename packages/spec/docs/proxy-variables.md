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
ignored, an empty entry is skipped, and letters are read without regard to case. Other white
space, such as a no-break space, is not ignored: an entry of it alone is refused. Each entry is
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

Every reader of `NO_PROXY` runs the examples in `proxy-variables.fixtures.json`, beside the
schemas. It ships in both packages: `terp_spec/proxy-variables.fixtures.json` in the wheel, where
`terp_spec.spec_dir()` finds it, and the npm package's root. A reader's tests read it there, or
copy it, naming the release they copied it from. `accepted` and `refused` are single entries.
Each `matches` case is `[entry, destination host, destination port, whether the entry matches]`.
