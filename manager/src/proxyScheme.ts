// The address of a SOCKS5 proxy is written without the "h".
//
// "socks5h" is the spelling of curl and Python for a SOCKS5 proxy that
// resolves the names itself. The manager and the kernel already hand the name
// of a target to the proxy in both spellings, so the two mean the same thing
// here and only one of them is written: the one the kernel reads. An address
// that was stored with the "h" is rewritten, so every place shows and saves
// one spelling. Every other address is left exactly as it is.
export function normalizeProxyServer(server: string): string {
  const text = String(server ?? "");
  return text.replace(/^(\s*)socks5h:\/\//i, "$1socks5://");
}
