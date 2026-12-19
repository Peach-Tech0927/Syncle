import { index, route, type RouteConfig } from "@react-router/dev/routes";

export default [
  index("home.tsx"),
  route("check", "routes/check.tsx"),
  route("login", "routes/login.tsx"),
  route("register", "routes/register.tsx"),
  route("adjust", "routes/adjust.tsx"),
  route("activities/:id", "routes/activity-detail.tsx"),
] satisfies RouteConfig;
