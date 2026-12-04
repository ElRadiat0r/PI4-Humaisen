import { useEffect, useState } from "react";
import { api } from "./api";

export default function useResource(path) {
  const [revision, setRevision] = useState(0);
  const [state, setState] = useState({ path: null, data: null, error: "" });
  useEffect(() => {
    let active = true;
    if (path) api(path).then((data) => {
      if (active) setState({ path, data, error: "" });
    }).catch((failure) => {
      if (active) setState({ path, data: null, error: failure.message });
    });
    return () => { active = false; };
  }, [path, revision]);
  return {
    data: state.path === path ? state.data : null,
    error: state.path === path ? state.error : "",
    reload: () => setRevision((value) => value + 1),
  };
}
