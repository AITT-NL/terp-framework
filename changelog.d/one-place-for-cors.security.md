**`create_app` refuses a CORS layer passed as middleware.** Which websites may call the API is
declared on the control plane, and an app that lets every website in (`*`) does not start in
production. Nothing read a `CORSMiddleware` passed to `create_app(middleware=[...])`, so an app
could open itself to every website that way, while its checks stayed green. `create_app` now
refuses that layer and every subclass of it, in every environment, and says where CORS is
declared. So do the refusals of a late `add_middleware`, which sent you to that place. We know of
no app that did this.
