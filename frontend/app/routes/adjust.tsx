import { useEffect, useState } from "react";

export default function Adjust() {
  const [authState, setAuthState] = useState("loading");

  useEffect(() => {
    fetch("/api/me").then((res) => {
      if (res.status === 401) setAuthState("login");
      else if (res.status === 403) setAuthState("forbidden");
      else if (res.status === 200) {
        res.json().then((data) => {
          if (data.permissions.access_scheduling) setAuthState("ok");
          else setAuthState("forbidden");
        });
      }
    });
  }, []);

  return <p>{authState}</p>;
}
