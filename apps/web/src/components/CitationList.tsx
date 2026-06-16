import {
  type CSSProperties,
  type ReactNode,
  useCallback,
  useEffect,
  useId,
  useLayoutEffect,
  useMemo,
  useRef,
  useState,
} from "react";
import { createPortal } from "react-dom";
import type { ChatCitation } from "../lib/types";

const CITATION_TOKEN_PATTERN = /\[(\d+)\]/g;
const INTERNAL_CITATION_PATTERNS = [
  /clinic_document/i,
  /dịch vụ phòng khám/i,
  /hệ thống a-care/i,
  /\ba\*?\s*-?\s*care\b/i,
  /\binstruction\b/i,
  /\bservices?\b/i,
  /has section/i,
  /has role/i,
  /default route/i,
  /can access/i,
  /can manage/i,
  /supports guest access/i,
  /khách chưa đăng nhập/i,
  /quản trị viên/i,
];

type Props = {
  citations: ChatCitation[];
};

type CitationBadgeProps = {
  citation?: ChatCitation | null;
  index: number;
};

type InlineCitationTextProps = {
  text: string;
  citations?: ChatCitation[];
  keyPrefix: string;
};

type CitationToken =
  | {
      kind: "text";
      value: string;
    }
  | {
      kind: "citation";
      index: number;
    };

function tokenizeCitationText(text: string): CitationToken[] {
  if (!text) return [];

  const tokens: CitationToken[] = [];
  let lastIndex = 0;
  let match: RegExpExecArray | null;

  CITATION_TOKEN_PATTERN.lastIndex = 0;

  while ((match = CITATION_TOKEN_PATTERN.exec(text)) !== null) {
    if (match.index > lastIndex) {
      tokens.push({
        kind: "text",
        value: text.slice(lastIndex, match.index),
      });
    }

    tokens.push({
      kind: "citation",
      index: Number(match[1]),
    });
    lastIndex = match.index + match[0].length;
  }

  if (lastIndex < text.length) {
    tokens.push({
      kind: "text",
      value: text.slice(lastIndex),
    });
  }

  return tokens;
}

function isMedicalCitation(citation?: ChatCitation | null) {
  if (!citation) return true;

  const haystack = [
    citation.title,
    citation.section_title,
    citation.category,
    citation.content,
  ]
    .filter(Boolean)
    .join(" ");

  return !INTERNAL_CITATION_PATTERNS.some((pattern) => pattern.test(haystack));
}

function summarizeCitation(citation?: ChatCitation | null, index?: number) {
  if (!citation) {
    return {
      title: `Nguồn tài liệu ${index ?? ""}`.trim(),
      snippet: "",
      meta: "",
    };
  }

  const title = citation.title?.trim() || `Nguồn tài liệu ${index ?? ""}`.trim();
  const meta = [citation.category, citation.section_title].filter(Boolean).join(" · ");
  const snippet = (citation.content || "")
    .replace(/\s+/g, " ")
    .replace(/\[[^\]]+\]/g, "")
    .trim()
    .slice(0, 220)
    .trim();

  return { title, snippet, meta };
}

function useCitationPopoverPosition(
  open: boolean,
  anchorRef: React.RefObject<HTMLButtonElement>,
  popoverRef: React.RefObject<HTMLDivElement>,
) {
  const [style, setStyle] = useState<CSSProperties>({
    visibility: "hidden",
    left: 0,
    top: 0,
  });
  const [placement, setPlacement] = useState<"top" | "bottom">("top");

  const updatePosition = useCallback(() => {
    const anchor = anchorRef.current;
    const popover = popoverRef.current;
    if (!anchor || !popover) return;

    const anchorRect = anchor.getBoundingClientRect();
    const popoverRect = popover.getBoundingClientRect();
    const viewportWidth = window.innerWidth;
    const viewportHeight = window.innerHeight;
    const gap = 10;
    const screenPadding = 10;

    let nextPlacement: "top" | "bottom" = "top";
    let top = anchorRect.top - popoverRect.height - gap;

    if (top < screenPadding) {
      nextPlacement = "bottom";
      top = anchorRect.bottom + gap;
    }

    if (top + popoverRect.height > viewportHeight - screenPadding) {
      top = Math.max(screenPadding, viewportHeight - popoverRect.height - screenPadding);
    }

    let left = anchorRect.left + anchorRect.width / 2 - popoverRect.width / 2;
    left = Math.min(left, viewportWidth - popoverRect.width - screenPadding);
    left = Math.max(left, screenPadding);

    setPlacement(nextPlacement);
    setStyle({
      left,
      top,
      visibility: "visible",
    });
  }, [anchorRef, popoverRef]);

  useLayoutEffect(() => {
    if (!open) return undefined;

    updatePosition();

    const handleReposition = () => updatePosition();
    window.addEventListener("resize", handleReposition);
    window.addEventListener("scroll", handleReposition, true);

    return () => {
      window.removeEventListener("resize", handleReposition);
      window.removeEventListener("scroll", handleReposition, true);
    };
  }, [open, updatePosition]);

  return { style, placement, updatePosition };
}

export function CitationBadge({ citation, index }: CitationBadgeProps) {
  if (!isMedicalCitation(citation)) return null;

  const tooltipId = useId();
  const anchorRef = useRef<HTMLButtonElement>(null);
  const popoverRef = useRef<HTMLDivElement>(null);
  const closeTimerRef = useRef<number | null>(null);
  const [open, setOpen] = useState(false);
  const { style, placement, updatePosition } = useCitationPopoverPosition(
    open,
    anchorRef,
    popoverRef,
  );
  const summary = useMemo(() => summarizeCitation(citation, index), [citation, index]);

  const clearCloseTimer = useCallback(() => {
    if (closeTimerRef.current !== null) {
      window.clearTimeout(closeTimerRef.current);
      closeTimerRef.current = null;
    }
  }, []);

  const openPopover = useCallback(() => {
    clearCloseTimer();
    setOpen(true);
  }, [clearCloseTimer]);

  const closePopover = useCallback(() => {
    clearCloseTimer();
    setOpen(false);
  }, [clearCloseTimer]);

  const scheduleClose = useCallback(() => {
    clearCloseTimer();
    closeTimerRef.current = window.setTimeout(() => {
      setOpen(false);
    }, 90);
  }, [clearCloseTimer]);

  useEffect(() => {
    if (!open) return undefined;

    const handlePointerDown = (event: MouseEvent | TouchEvent) => {
      const target = event.target as Node | null;
      if (
        target &&
        (anchorRef.current?.contains(target) || popoverRef.current?.contains(target))
      ) {
        return;
      }
      closePopover();
    };

    const handleEscape = (event: KeyboardEvent) => {
      if (event.key === "Escape") {
        closePopover();
      }
    };

    document.addEventListener("mousedown", handlePointerDown);
    document.addEventListener("touchstart", handlePointerDown, { passive: true });
    document.addEventListener("keydown", handleEscape);

    return () => {
      document.removeEventListener("mousedown", handlePointerDown);
      document.removeEventListener("touchstart", handlePointerDown);
      document.removeEventListener("keydown", handleEscape);
    };
  }, [closePopover, open]);

  useEffect(() => {
    if (!open) return undefined;

    const frame = window.requestAnimationFrame(() => updatePosition());
    return () => window.cancelAnimationFrame(frame);
  }, [open, updatePosition, summary.meta, summary.snippet, summary.title]);

  useEffect(() => {
    return () => clearCloseTimer();
  }, [clearCloseTimer]);

  return (
    <span className="citation-anchor">
      <button
        ref={anchorRef}
        type="button"
        className="citation-badge"
        aria-label={`Citation ${index}`}
        aria-describedby={open ? tooltipId : undefined}
        onMouseEnter={openPopover}
        onMouseLeave={scheduleClose}
        onFocus={openPopover}
        onBlur={scheduleClose}
        onClick={() => {
          if (open) {
            closePopover();
          } else {
            openPopover();
          }
        }}
      >
        {index}
      </button>

      {open && typeof document !== "undefined"
        ? createPortal(
            <div
              ref={popoverRef}
              id={tooltipId}
              role="tooltip"
              className={`citation-popover citation-popover--${placement}`}
              style={style}
              onMouseEnter={openPopover}
              onMouseLeave={scheduleClose}
            >
              <div className="citation-popover-label">Nguồn tài liệu</div>
              <div className="citation-popover-title">{summary.title}</div>
              {summary.meta ? <div className="citation-popover-meta">{summary.meta}</div> : null}
              {summary.snippet ? (
                <div className="citation-popover-snippet">{summary.snippet}</div>
              ) : (
                <div className="citation-popover-snippet">
                  Nguồn tài liệu: {summary.title}
                </div>
              )}
            </div>,
            document.body,
          )
        : null}
    </span>
  );
}

export function InlineCitationText({
  text,
  citations = [],
  keyPrefix,
}: InlineCitationTextProps) {
  const tokens = useMemo(() => tokenizeCitationText(text), [text]);

  if (!tokens.length) {
    return <>{text}</>;
  }

  return (
    <>
      {tokens.map((token, tokenIndex): ReactNode => {
        if (token.kind === "text") {
          return (
            <span key={`${keyPrefix}-text-${tokenIndex}`} className="citation-text-segment">
              {token.value}
            </span>
          );
        }

        return (
          <CitationBadge
            key={`${keyPrefix}-citation-${tokenIndex}-${token.index}`}
            citation={citations[token.index - 1]}
            index={token.index}
          />
        );
      })}
    </>
  );
}

export default function CitationList({ citations }: Props) {
  const visible = citations
    .map((citation, index) => ({ citation, index: index + 1 }))
    .filter(({ citation }) => isMedicalCitation(citation));

  if (!visible.length) return null;

  return (
    <div className="citations-inline-row" aria-label="Citations">
      {visible.map(({ citation, index }) => (
        <CitationBadge
          key={citation.source_id ?? `${citation.chunk_id}-${index}`}
          citation={citation}
          index={index}
        />
      ))}
    </div>
  );
}
