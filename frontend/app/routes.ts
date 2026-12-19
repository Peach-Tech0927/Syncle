import { index, layout, route, type RouteConfig } from "@react-router/dev/routes";

export default [
  layout("routes/public.tsx", [
    index("home.tsx"),
    route("check", "routes/check.tsx"),
    route("login", "routes/login.tsx"),
    route("activities/:id", "routes/activity-detail.tsx"),
  ]),
  layout("routes/organizer.tsx", [
    route("register", "routes/register.tsx"),
    route("adjust", "routes/adjust.tsx"),
  ]),
] satisfies RouteConfig;
