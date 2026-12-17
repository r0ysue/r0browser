import test from "node:test";
import assert from "node:assert/strict";
import { normalizeProxyServer } from "../src/proxyScheme.ts";

// The address of a SOCKS5 proxy is written without the "h" that curl and
// Python use for the same thing: the manager and the kernel both hand the name
// of a target to the proxy itself. An address that carries the "h" is
// rewritten, so every place shows and saves one spelling.

test("a socks5h address is written as socks5", () => {
  assert.equal(
    normalizeProxyServer("socks5h://127.0.0.1:1080"),
    "socks5://127.0.0.1:1080",
  );
});

test("the scheme is recognised whatever its case", () => {
  assert.equal(
    normalizeProxyServer("SOCKS5H://127.0.0.1:1080"),
    "socks5://127.0.0.1:1080",
  );
});

test("a credential in the address is kept", () => {
  assert.equal(
    normalizeProxyServer("socks5h://user:pass@127.0.0.1:1080"),
    "socks5://user:pass@127.0.0.1:1080",
  );
});

test("an address that is already socks5 is left alone", () => {
  assert.equal(
    normalizeProxyServer("socks5://127.0.0.1:1080"),
    "socks5://127.0.0.1:1080",
  );
});

test("the other schemes are left alone", () => {
  assert.equal(normalizeProxyServer("http://127.0.0.1:8080"), "http://127.0.0.1:8080");
  assert.equal(normalizeProxyServer("https://127.0.0.1:8443"), "https://127.0.0.1:8443");
});

test("an address without a scheme is left alone", () => {
  assert.equal(normalizeProxyServer("127.0.0.1:59812"), "127.0.0.1:59812");
});

test("only the scheme is rewritten, not a host that carries the same letters", () => {
  assert.equal(
    normalizeProxyServer("http://socks5h.example.com:8080"),
    "http://socks5h.example.com:8080",
  );
});

test("an empty address stays empty", () => {
  assert.equal(normalizeProxyServer(""), "");
});
