// Shared with the website via scripts/sync-cli-guide.py.
import { useEffect, useMemo, useRef, useState, type ReactNode } from "react";
import { Check, Copy, Search, X } from "lucide-react";
import { chapters, type Platform } from "./manual";
import "./cli-manual.css";

type Props = {
  international: boolean;
  english: boolean;
  platform: Platform;
  onPlatformChange: (platform: Platform) => void;
  agentPrompt: string;
  installation?: ReactNode;
  account?: ReactNode;
  sdk?: ReactNode;
};

function Example({ value, english }: { value: string; english: boolean }) {
  const [status, setStatus] = useState<"idle" | "copied" | "failed">("idle");
  useEffect(() => {
    if (status === "idle") return;
    const timer = window.setTimeout(() => setStatus("idle"), 2500);
    return () => window.clearTimeout(timer);
  }, [status]);
  async function copy() {
    try {
      await navigator.clipboard.writeText(value);
      setStatus("copied");
    } catch {
      setStatus("failed");
    }
  }
  return (
    <div className="cli-example">
      <pre>
        <code>{value}</code>
      </pre>
      <button type="button" onClick={copy} aria-live="polite">
        {status === "copied" ? <Check size={14} /> : <Copy size={14} />}
        {status === "copied" ? (english ? "Copied" : "已复制") : english ? "Copy" : "复制"}
      </button>
      {status === "failed" && (
        <span role="alert">
          {english ? "Select the text and copy it manually." : "复制失败，请选中文字手动复制。"}
        </span>
      )}
    </div>
  );
}

export default function CliManual({
  english,
  international,
  platform,
  onPlatformChange,
  agentPrompt,
  installation,
  account,
  sdk,
}: Props) {
  const tr = (zh: string, en: string) => (english ? en : zh);
  const [query, setQuery] = useState("");
  const [active, setActive] = useState("install");
  const content = useRef<HTMLDivElement>(null);
  const terms = query.trim().toLowerCase().split(/\s+/).filter(Boolean);
  const guide = useMemo(
    () => chapters(english, platform, agentPrompt, international),
    [english, platform, agentPrompt, international],
  );
  const sections = guide
    .map((chapter, index) => ({
      ...chapter,
      number: String(index + 1).padStart(2, "0"),
      items: chapter.items.filter((item) => {
        const text = [chapter.title, item.title, item.body, ...item.examples]
          .join(" ")
          .toLowerCase();
        return terms.every((term) => text.includes(term));
      }),
    }))
    .filter((section) => section.items.length);
  const showSdk = sdk && terms.every((term) => "sdk python node.js .net".includes(term));
  const links = sections.map(({ id, title, number }) => ({ id, title, number }));
  if (showSdk)
    links.push({
      id: "sdk",
      title: tr("SDK 示例", "SDK examples"),
      number: String(guide.length + 1),
    });

  useEffect(() => {
    const node = content.current!;
    const scroller = node.closest(".cli-guide-scroll");
    const target = scroller ?? window;
    const headings = Array.from(node.querySelectorAll("[data-chapter]"));
    function update() {
      const top = scroller
        ? scroller.getBoundingClientRect().top + 40
        : window.matchMedia("(max-width: 820px)").matches
          ? 240
          : 150;
      const current =
        headings.filter((el) => el.getBoundingClientRect().top <= top).pop() ?? headings[0];
      if (current) setActive(current.id);
    }
    update();
    target.addEventListener("scroll", update, { passive: true });
    window.addEventListener("resize", update);
    return () => {
      target.removeEventListener("scroll", update);
      window.removeEventListener("resize", update);
    };
  }, [query, platform, english]);

  function search(value: string) {
    setQuery(value);
    const node = content.current!;
    if (!node.closest("dialog") && window.location.hash) {
      window.history.replaceState(
        window.history.state,
        "",
        window.location.pathname + window.location.search,
      );
    }
    if (node.getBoundingClientRect().top < 0)
      node.scrollIntoView({ block: "start", behavior: "instant" });
  }
  useEffect(() => {
    if (!query || content.current?.closest("dialog")) return;
    function resetForLink() {
      const id = window.location.hash.slice(1);
      if (!id) return;
      setQuery("");
      window.requestAnimationFrame(() => document.getElementById(id)?.scrollIntoView());
    }
    window.addEventListener("hashchange", resetForLink);
    return () => window.removeEventListener("hashchange", resetForLink);
  }, [query]);

  function jump(id: string) {
    const el = document.getElementById(id);
    if (!el) return;
    if (el.closest("dialog") || query) el.scrollIntoView({ block: "start" });
    else window.location.hash = id;
    setActive(id);
  }

  return (
    <div className="cli-manual">
      <div className="cli-index" role="navigation" aria-label={tr("文档目录", "Guide contents")}>
        <div className="cli-search">
          <Search size={16} />
          <input
            type="text"
            aria-label={tr("搜索文档", "Search guide")}
            placeholder={tr("搜索命令或错误码", "Search commands or errors")}
            value={query}
            onChange={(e) => search(e.target.value)}
          />
          {query && (
            <button
              type="button"
              aria-label={tr("清空搜索", "Clear search")}
              onClick={() => search("")}
            >
              <X size={15} />
            </button>
          )}
        </div>
        <select
          className="cli-platform"
          aria-label={tr("命令平台", "Command platform")}
          value={platform}
          onChange={(e) => onPlatformChange(e.target.value as Platform)}
        >
          <option value="setup">Windows · EXE</option>
          <option value="windows">Windows · ZIP</option>
          <option value="linux">Linux · Bash</option>
        </select>
        <div className="cli-chapters">
          {links.map(({ id, number, title }) => (
            <a
              href={"#" + id}
              key={id}
              aria-current={active === id ? "location" : undefined}
              onClick={(e) => {
                if (e.currentTarget.closest("dialog") || query) {
                  e.preventDefault();
                  jump(id);
                }
              }}
            >
              <span>{number}</span>
              {title}
            </a>
          ))}
        </div>
        {!!links.length && (
          <select
            className="cli-jump"
            aria-label={tr("跳转章节", "Jump to chapter")}
            value={active}
            onChange={(e) => jump(e.target.value)}
          >
            {links.map((link) => (
              <option key={link.id} value={link.id}>
                {link.number + "  " + link.title}
              </option>
            ))}
          </select>
        )}
      </div>
      <div className="cli-content" ref={content}>
        {!links.length && (
          <div role="status" className="cli-empty">
            {tr(
              "没有匹配的内容。可以试试 init、browser 或错误码。",
              "No matches. Try init, browser or an error code.",
            )}
            <button type="button" onClick={() => search("")}>
              {tr("查看全部", "Show all")}
            </button>
          </div>
        )}
        {sections.map((section) => (
          <section key={section.id} id={section.id} className="cli-chapter" data-chapter>
            <h2>
              <span>{section.number}</span>
              {section.title}
            </h2>
            {section.id === "install" && !terms.length && installation}
            {section.id === "auth" && account}
            {section.items.map((item) => (
              <div key={item.title} className="cli-topic">
                <h3>{item.title}</h3>
                <p>{item.body}</p>
                {item.examples.map((example) => (
                  <Example key={example} value={example} english={english} />
                ))}
              </div>
            ))}
          </section>
        ))}
        {showSdk && (
          <div data-chapter id="sdk">
            {sdk}
          </div>
        )}
      </div>
    </div>
  );
}
