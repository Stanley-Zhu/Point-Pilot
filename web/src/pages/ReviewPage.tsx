import { useEffect, useId, useMemo, useRef, useState, type ReactNode, type Ref } from "react";
import { Link, useSearchParams } from "react-router";
import { ApiError, USE_SAMPLE } from "../api/client";
import {
  useInvalidateAfterReview,
  useResolveReviewItem,
  useReviewItems,
  type ReviewAction,
  type ReviewItemRead,
  type ReviewStatusFilter,
} from "../api/reviewItems";
import { formatOccurredAt } from "../lib/ledgerDisplay";
import {
  REVIEW_ACTION_LABEL,
  REVIEW_ACTION_RESULT,
  REVIEW_STATUS_LABEL,
  actionConsequence,
  describeWrittenEvent,
  heldDescription,
  heldReason,
  isSnapshotStored,
  ledgerEventCount,
  previewDescription,
  reviewItemTitle,
} from "../lib/reviewDisplay";
import "../styles/ledger.css";
import "../styles/review.css";

/* Requires a <QueryClientProvider> and a router above it. */

const NO_API = "Check that the API is running, then try again.";

const STATUS_FILTERS: readonly { value: ReviewStatusFilter; label: string }[] = [
  { value: "pending", label: "Pending" },
  { value: "resolved", label: "Resolved" },
  { value: "dismissed", label: "Dismissed" },
  { value: "all", label: "All" },
];

const EMPTY_TEXT: Record<ReviewStatusFilter, string> = {
  pending: "Nothing to review.",
  resolved: "No resolved items yet.",
  dismissed: "No dismissed items.",
  all: "No review items yet.",
};

/** The ?status= in the URL; anything unknown falls back to the default, Pending. */
function parseStatus(param: string | null): ReviewStatusFilter {
  return STATUS_FILTERS.find((f) => f.value === param)?.value ?? "pending";
}

function isStatus(error: unknown, status: number): boolean {
  return error instanceof ApiError && error.status === status;
}

function apiMessages(error: unknown, fallback: string): string[] {
  return error instanceof ApiError && error.messages.length > 0 ? error.messages : [fallback];
}

interface CardError {
  text: string;
  /** The item on screen is out of date, so offer to refetch it. */
  stale: boolean;
}

function resolveError(error: unknown): CardError {
  if (isStatus(error, 409)) {
    // The API names the events to undo before the item can be decided again, if it has any.
    const why = apiMessages(error, "This item was already resolved or discarded, perhaps in another tab.").join(" ");
    return { text: `${why} Refresh to see what was decided.`, stale: true };
  }
  if (isStatus(error, 404)) return { text: "This item no longer exists.", stale: true };
  if (isStatus(error, 422)) {
    const why = apiMessages(error, "The API refused it.").join(" ");
    return { text: `Couldn't resolve it. ${why} It's still pending.`, stale: false };
  }
  return { text: `Couldn't resolve it. ${NO_API}`, stale: false };
}

function dismissConfirmText(item: ReviewItemRead): string {
  const title = reviewItemTitle(item);
  // Only the first letter: the rest holds program names.
  return `Discard the ${title.charAt(0).toLowerCase()}${title.slice(1)}? Nothing is saved, and this can't be undone.`;
}

function successText(item: ReviewItemRead, action: ReviewAction, resolved: ReviewItemRead): string {
  const n = resolved.resolution?.events.length ?? 0;
  const written = n === 0 ? "" : ` ${n === 1 ? "1 ledger event was" : `${n} ledger events were`} written.`;
  return `${reviewItemTitle(item)}: ${REVIEW_ACTION_RESULT[action].toLowerCase()}.${written}`;
}

function StatusFilter({ current }: { current: ReviewStatusFilter }) {
  return (
    <nav aria-label="Review status" className="point-pilot-review-filter">
      <ul>
        {STATUS_FILTERS.map((f) => (
          <li key={f.value}>
            {/* In the URL, so a filter survives a refresh and Back returns to the last one. */}
            <Link
              to={f.value === "pending" ? "/review" : `/review?status=${f.value}`}
              preventScrollReset
              className={`point-pilot-nav-link${f.value === current ? " point-pilot-nav-link-active" : ""}`}
              aria-current={f.value === current ? "true" : undefined}
            >
              {f.label}
            </Link>
          </li>
        ))}
      </ul>
    </nav>
  );
}

interface Resolving {
  itemId: number;
  action: ReviewAction;
}

function Choices({
  item,
  title,
  resolving,
  onResolve,
}: {
  item: ReviewItemRead;
  title: string;
  resolving: Resolving | null;
  onResolve: (item: ReviewItemRead, action: ReviewAction) => void;
}) {
  const baseId = useId();
  const headingId = `${baseId}-heading`;

  return (
    <section aria-labelledby={headingId} className="point-pilot-review-choices">
      <h3 id={headingId} className="point-pilot-review-subtitle">
        {USE_SAMPLE ? "The choices" : "What is it?"}
      </h3>
      {isSnapshotStored(item) && (
        <p className="point-pilot-review-note">
          The snapshot is already saved from the earlier decision, so it can't be discarded. What's
          left is whether to correct balance history with it or keep it as a record.
        </p>
      )}
      <ul className="point-pilot-review-actions">
        {item.allowed_actions.map((action) => {
          const consequenceId = `${baseId}-${action}`;
          const pressed = resolving?.itemId === item.id && resolving.action === action;
          return (
            <li key={action}>
              {USE_SAMPLE ? (
                // Sample data can't be written, so the choices are listed but not offered.
                <b className="point-pilot-review-action-name">{REVIEW_ACTION_LABEL[action]}</b>
              ) : (
                <button
                  type="button"
                  className={`point-pilot-button${action === "dismiss" ? " point-pilot-button-quiet" : ""}`}
                  // aria-disabled rather than disabled, so the pressed button keeps focus.
                  aria-disabled={resolving !== null}
                  aria-describedby={consequenceId}
                  onClick={() => onResolve(item, action)}
                >
                  {pressed ? "Saving…" : REVIEW_ACTION_LABEL[action]}{" "}
                  {/* Each card has the same buttons; this tells them apart out of context. */}
                  <span className="point-pilot-sr-only">{title}</span>
                </button>
              )}
              <p id={consequenceId} className="point-pilot-hint">
                {actionConsequence(item, action)}
              </p>
            </li>
          );
        })}
      </ul>
    </section>
  );
}

/** Decisions that were undone, oldest first, so a re-opened item shows what was chosen before. */
function PreviousDecisions({ item }: { item: ReviewItemRead }) {
  const headingId = useId();
  if (item.previous_resolutions.length === 0) return null;

  return (
    <section aria-labelledby={headingId} className="point-pilot-review-previous">
      <h3 id={headingId} className="point-pilot-review-subtitle">
        Previous decisions
      </h3>
      <ul className="point-pilot-review-previous-list">
        {item.previous_resolutions.map((r) => (
          <li key={r.id}>
            <p>
              <span className="point-pilot-badge point-pilot-badge-first">Undone</span>{" "}
              {REVIEW_ACTION_RESULT[r.action]} on{" "}
              <time dateTime={r.resolved_at}>{formatOccurredAt(r.resolved_at)}</time>. It wrote{" "}
              {ledgerEventCount(r.events.length)}, since undone:
            </p>
            <ul className="point-pilot-review-events">
              {r.events.map((e) => (
                <li key={e.id}>
                  <Link to={`/accounts/${e.account_id}`} className="point-pilot-link">
                    {describeWrittenEvent(item, e)}
                  </Link>
                </li>
              ))}
            </ul>
          </li>
        ))}
      </ul>
    </section>
  );
}

function Outcome({ item }: { item: ReviewItemRead }) {
  const headingId = useId();
  const resolution = item.resolution;
  if (!resolution) return null;
  const { action, events } = resolution;
  // A re-decided snapshot item reuses the snapshot its first decision stored.
  const snapshotSaved = isSnapshotStored(item)
    ? "The snapshot saved by the earlier decision was kept."
    : "The snapshot was saved.";

  let written: ReactNode;
  if (action === "dismiss") {
    written = <p>Nothing was saved.</p>;
  } else if (events.length === 0) {
    written = (
      <p>{resolution.snapshot_id !== null ? `${snapshotSaved} No ledger events were written.` : "No ledger events were written."}</p>
    );
  } else {
    written = (
      <>
        <p>
          {resolution.snapshot_id !== null && `${snapshotSaved} `}
          Ledger events written:
        </p>
        <ul className="point-pilot-review-events">
          {events.map((e) => (
            <li key={e.id}>
              <Link to={`/accounts/${e.account_id}`} className="point-pilot-link">
                {describeWrittenEvent(item, e)}
              </Link>
            </li>
          ))}
        </ul>
      </>
    );
  }

  return (
    <section aria-labelledby={headingId} className="point-pilot-review-outcome">
      <h3 id={headingId} className="point-pilot-review-subtitle">
        Decision
      </h3>
      <p>
        {REVIEW_ACTION_RESULT[action]} on{" "}
        <time dateTime={resolution.resolved_at}>{formatOccurredAt(resolution.resolved_at)}</time>.
      </p>
      {written}
    </section>
  );
}

function ReviewCard({
  item,
  resolving,
  error,
  onResolve,
  onRefresh,
}: {
  item: ReviewItemRead;
  resolving: Resolving | null;
  error: CardError | undefined;
  onResolve: (item: ReviewItemRead, action: ReviewAction) => void;
  onRefresh: () => void;
}) {
  const headingId = useId();
  const title = reviewItemTitle(item);
  const preview = previewDescription(item);
  const pending = item.status === "pending";
  const reopened = pending && item.previous_resolutions.length > 0;

  return (
    // tabIndex so Load more can move focus to the first card it added.
    <article className="point-pilot-review-card" aria-labelledby={headingId} tabIndex={-1}>
      <div className="point-pilot-review-top">
        <h2 id={headingId} className="point-pilot-review-title">
          {title}
        </h2>
        <span className="point-pilot-badge">{REVIEW_STATUS_LABEL[item.status]}</span>
      </div>
      <p className="point-pilot-review-meta">
        Held <time dateTime={item.created_at}>{formatOccurredAt(item.created_at)}</time>
      </p>
      {reopened && (
        <p className="point-pilot-review-reopened">
          <span className="point-pilot-badge point-pilot-badge-first">Back in the queue</span> The
          last decision was undone, so it's waiting for a decision again.
        </p>
      )}
      <dl className="point-pilot-review-facts">
        <dt>Held entry</dt>
        <dd>{heldDescription(item)}</dd>
        <dt>Why it was held</dt>
        <dd>{heldReason(item)}</dd>
        {preview && (
          <>
            <dt>Before you choose</dt>
            <dd>{preview}</dd>
          </>
        )}
      </dl>
      <PreviousDecisions item={item} />
      {pending ? (
        <Choices item={item} title={title} resolving={resolving} onResolve={onResolve} />
      ) : (
        <Outcome item={item} />
      )}
      {error && (
        <div className="point-pilot-review-error" role="alert">
          <span>{error.text}</span>
          {error.stale && (
            <button type="button" className="point-pilot-link" onClick={onRefresh}>
              Refresh the list
            </button>
          )}
        </div>
      )}
    </article>
  );
}

function ReviewCards({
  items,
  listRef,
  ...card
}: {
  items: ReviewItemRead[];
  listRef: Ref<HTMLUListElement>;
  resolving: Resolving | null;
  errors: Record<number, CardError>;
  onResolve: (item: ReviewItemRead, action: ReviewAction) => void;
  onRefresh: () => void;
}) {
  return (
    <ul className="point-pilot-review-list" ref={listRef}>
      {items.map((item) => (
        <li key={item.id}>
          <ReviewCard
            item={item}
            resolving={card.resolving}
            error={card.errors[item.id]}
            onResolve={card.onResolve}
            onRefresh={card.onRefresh}
          />
        </li>
      ))}
    </ul>
  );
}

function ReviewList({ status }: { status: ReviewStatusFilter }) {
  const items = useReviewItems(status);
  const resolve = useResolveReviewItem();
  const invalidate = useInvalidateAfterReview();
  const [resolving, setResolving] = useState<Resolving | null>(null);
  const [errors, setErrors] = useState<Record<number, CardError>>({});
  const [feedback, setFeedback] = useState<string | null>(null);
  // Bumped with each message, so focus moves to it even when the text repeats.
  const [feedbackCount, setFeedbackCount] = useState(0);
  const feedbackRef = useRef<HTMLParagraphElement>(null);

  const loaded = useMemo(() => items.data?.pages.flatMap((p) => p.review_items) ?? [], [items.data]);

  // As on the ledger: Load more can vanish after the last page, so focus goes to the first new
  // card, where reading continues.
  const listRef = useRef<HTMLUListElement>(null);
  const focusCardAt = useRef<number | null>(null);
  useEffect(() => {
    const index = focusCardAt.current;
    const card = index === null ? null : listRef.current?.children[index]?.querySelector("article");
    if (!card) return;
    focusCardAt.current = null;
    card.focus();
  }, [loaded]);

  async function loadMore() {
    if (items.isFetchingNextPage) return;
    focusCardAt.current = loaded.length;
    const result = await items.fetchNextPage();
    if (result.isError) focusCardAt.current = null;
  }

  // A resolved card leaves the Pending list, taking the pressed button with it, so focus would
  // fall to <body>; the confirmation is the next sensible place.
  useEffect(() => {
    if (feedbackCount > 0) feedbackRef.current?.focus();
  }, [feedbackCount]);

  function announce(text: string) {
    setFeedback(text);
    setFeedbackCount((n) => n + 1);
  }

  function clearError(itemId: number) {
    setErrors((errors) => {
      const rest = { ...errors };
      delete rest[itemId];
      return rest;
    });
  }

  function handleResolve(item: ReviewItemRead, action: ReviewAction) {
    if (resolve.isPending) return;
    if (action === "dismiss" && !window.confirm(dismissConfirmText(item))) return;
    setFeedback(null);
    clearError(item.id);
    setResolving({ itemId: item.id, action });
    resolve.mutate(
      { itemId: item.id, action },
      {
        onSuccess: (resolved) => announce(successText(item, action, resolved)),
        // Focus stays on the pressed button, which is still there, next to the message.
        onError: (error) => setErrors((e) => ({ ...e, [item.id]: resolveError(error) })),
        onSettled: () => setResolving(null),
      }
    );
  }

  async function handleRefresh() {
    setErrors({});
    await invalidate();
    announce("The list has been refreshed.");
  }

  let body: ReactNode;
  if (items.isPending) {
    body = (
      <div className="point-pilot-state" aria-busy="true">
        Loading review items…
      </div>
    );
  } else if (items.data === undefined) {
    body = (
      <div className="point-pilot-state" role="alert">
        <b>Couldn't load the review items.</b>
        <span>{NO_API}</span>
        <button type="button" className="point-pilot-link" onClick={() => items.refetch()}>
          Try again
        </button>
      </div>
    );
  } else if (loaded.length === 0) {
    body = (
      <div className="point-pilot-state">
        <b>{EMPTY_TEXT[status]}</b>
        {status === "pending" && (
          <span>Entries dated on or before an account's latest balance snapshot are held here.</span>
        )}
      </div>
    );
  } else {
    body = (
      <>
        <ReviewCards
          items={loaded}
          listRef={listRef}
          resolving={resolving}
          errors={errors}
          onResolve={handleResolve}
          onRefresh={handleRefresh}
        />
        {items.isFetchNextPageError && (
          <p className="point-pilot-refresh" role="alert">
            Couldn't load more review items. {NO_API}
          </p>
        )}
        {items.hasNextPage && (
          <button
            type="button"
            className="point-pilot-button point-pilot-load-more"
            aria-disabled={items.isFetchingNextPage}
            onClick={loadMore}
          >
            {items.isFetchingNextPage ? "Loading more…" : "Load more items"}
          </button>
        )}
      </>
    );
  }

  return (
    <>
      {items.isRefetchError && (
        <p className="point-pilot-refresh" role="alert">
          Couldn't refresh the review items; showing the last ones loaded.{" "}
          <button type="button" className="point-pilot-link" onClick={() => items.refetch()}>
            Try again
          </button>
        </p>
      )}
      {/* Always mounted, so screen readers announce the text when it appears. */}
      <p ref={feedbackRef} tabIndex={-1} className="point-pilot-feedback" role="status">
        {feedback}
      </p>
      {body}
    </>
  );
}

/** Held entries waiting for a decision, and the ones already decided. */
export default function ReviewPage() {
  const [params] = useSearchParams();
  const status = parseStatus(params.get("status"));

  // One <h1> in every state, so AppLayout's focus lands on it.
  return (
    <>
      <title>Review queue · Point Pilot</title>
      <header className="point-pilot-header">
        <h1 className="point-pilot-page-title" tabIndex={-1}>
          Review queue
        </h1>
        <p className="point-pilot-sub">
          Entries dated behind an account's latest balance snapshot wait here, unwritten, until you
          decide what they are.
        </p>
      </header>
      {USE_SAMPLE && (
        <p className="point-pilot-note point-pilot-sample-note">
          Sample data is read only: resolving items needs the API.
        </p>
      )}
      <StatusFilter current={status} />
      {/* Keyed so a tab's messages and card errors don't carry over to another. */}
      <ReviewList key={status} status={status} />
    </>
  );
}
