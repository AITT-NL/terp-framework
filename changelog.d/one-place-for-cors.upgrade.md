**You pass a `CORSMiddleware` to `create_app(middleware=[...])`.** The app no longer starts, also
on your own machine. Remove the layer and declare `SecurityConfig(cors=...)` on the control plane:
`CorsPolicy.from_environment()` allows the websites that `BACKEND_CORS_ORIGINS` names in each
environment, and `CorsPolicy.allow([...])` allows a list in your code. Both take
`allow_credentials`, `allow_methods`, `allow_headers` and `expose_headers`. Name each website: a
pattern (`allow_origin_regex`) is not supported, and `*` works only in `CorsPolicy.allow`, without
credentials and outside production. If only pages on the app's own address call the API,
`CorsPolicy.disabled(reason=...)` is enough.
`uv run terp guide security` explains the choice. Other middleware works as before.
