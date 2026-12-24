// Direct authenticated requests avoid proxy body limits and long-lived function invocations.
export function remote(path,options={}) {
  const api=process.env.NEXT_PUBLIC_API_ORIGIN;
  if (api && path.startsWith('/api/') && (options.body instanceof FormData ||
      /^\/api\/(assistant\/|youtube-summary|conversations\/)/.test(path))) return api+path;
  return path;
}
