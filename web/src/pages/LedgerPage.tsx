import {
  useEffect,
  useId,
  useMemo,
  useRef,
  useState,
  type FormEvent,
  type ReactNode,
  type Ref,
} from "react";
import { Link, useParams } from "react-router";
import { useBalances, type AccountBalance } from "../api/balances";
import { ApiError, USE_SAMPLE } from "../api/client";
import {
  MANUAL_EVENT_KINDS,
  useAccountEvents,
  useCreateEvent,
  useReverseEvent,
  type EventPostOutcome,
  type LedgerEventRead,
  type ManualEventKind,
} from "../api/ledgerEvents";
import { formatPoints, isClosed } from "../lib/balanceDisplay";
import {
  EVENT_KIND_LABEL,
  MANUAL_KIND_HINT,
  describeEvent,
  formatOccurredAt,
  formatSignedPoints,
  isTransferLeg,
  localInputToIso,
  parseAccountId,
  pointsError,
  signedPoints,
  toLocalInputValue,
  undoneEventIds,
} from "../lib/ledgerDisplay";
import { KIND_LABEL } from "../lib/programDisplay";
import { heldEventNotice } from "../lib/reviewDisplay";
import "../styles/ledger.css";
import "../styles/table.css";

/* Requires a <QueryClientProvider> above it, and a router supplying :accountId. */

function isStatus(error: unknown, status: number): boolean {
  return error instanceof ApiError && error.status === status;
}

/** The API's own words for a rejected request, or `fallback` when it gave none. */
function apiMessages(error: unknown, fallback: string): string[] {
  return error instanceof ApiError && error.messages.length > 0 ? error.messages : [fallback];
}

function AccountSummary({ account }: { account: AccountBalance }) {
  return (
    <>
      <p className={`point-pilot-ledger-pts${account.points < 0 ? " point-pilot-neg" : ""}`}>
        {formatPoints(account.points)}
        <small>{account.currency_name}</small>
      </p>
      <p className="point-pilot-sub">
        {KIND_LABEL[account.program_kind]}
        {account.member_ref && ` · Member ending ${account.member_ref}`}
        {isClosed(account) && " · Closed"}
      </p>
    </>
  );
}

const NO_API = "Check that the API is running, then try again.";

function AddEventForm({ accountId, currencyName }: { accountId: number; currencyName: string }) {
  const create = useCreateEvent(accountId);
  const [kind, setKind] = useState<ManualEventKind>("earn");
  const [points, setPoints] = useState("");
  const [occurredAt, setOccurredAt] = useState(() => toLocalInputValue(new Date()));
  const [note, setNote] = useState("");
  const [pointsInvalid, setPointsInvalid] = useState(false);
  const [dateInvalid, setDateInvalid] = useState(false);
  // What the last add came back as: recorded, or held for review (and so not in the ledger yet).
  const [outcome, setOutcome] = useState<EventPostOutcome["outcome"] | null>(null);
  const [heldText, setHeldText] = useState("");
  // Focus is moved after the render that shows the field's error or clears it, so a screen
  // reader reads the field with its current description. The counter forces that render even
  // when a repeated invalid submit changes no other state.
  const [focusRequests, setFocusRequests] = useState(0);
  const focusNext = useRef<HTMLInputElement | null>(null);
  const pointsRef = useRef<HTMLInputElement>(null);
  const dateRef = useRef<HTMLInputElement>(null);
  const ids = {
    heading: useId(),
    kind: useId(),
    points: useId(),
    pointsHint: useId(),
    pointsError: useId(),
    date: useId(),
    dateHint: useId(),
    dateError: useId(),
    note: useId(),
  };

  const preview = signedPoints(kind, points);

  useEffect(() => {
    focusNext.current?.focus();
    focusNext.current = null;
  }, [focusRequests]);

  function requestFocus(input: HTMLInputElement | null) {
    focusNext.current = input;
    setFocusRequests((n) => n + 1);
  }

  function handleSubmit(e: FormEvent<HTMLFormElement>) {
    e.preventDefault();
    // aria-disabled rather than disabled while sending, so the button keeps focus; hence this guard.
    if (create.isPending) return;
    const signed = signedPoints(kind, points);
    const iso = localInputToIso(occurredAt);
    setPointsInvalid(signed === null);
    setDateInvalid(iso === null);
    setOutcome(null);
    if (signed === null || iso === null) {
      // The first invalid field, so its error is read out; nothing else announces it.
      requestFocus(signed === null ? pointsRef.current : dateRef.current);
      return;
    }

    create.mutate(
      { kind, points: signed, occurred_at: iso, note: note.trim() || null },
      {
        onSuccess: (result) => {
          // Kind and date stay, as backfilling often enters several of the same in a row. A
          // held event is cleared too: it's saved in the review queue, and resending would hold
          // a second copy.
          setPoints("");
          setNote("");
          setOutcome(result.outcome);
          if (result.outcome === "held") setHeldText(heldEventNotice(result.review_item));
          // Ready for the next event; the status message announces this one.
          requestFocus(pointsRef.current);
        },
      }
    );
  }

  let serverError: ReactNode = null;
  if (create.isError) {
    const error = create.error;
    const lines = isStatus(error, 404)
      ? ["This account no longer exists."]
      : isStatus(error, 422)
        ? apiMessages(error, "The API rejected the event.")
        : [NO_API];
    serverError = (
      <div className="point-pilot-form-error" role="alert">
        <b>Couldn't add the event.</b>
        {lines.length === 1 ? (
          <span>{lines[0]}</span>
        ) : (
          <ul>
            {lines.map((line) => (
              <li key={line}>{line}</li>
            ))}
          </ul>
        )}
      </div>
    );
  }

  return (
    <section className="point-pilot-ledger-section" aria-labelledby={ids.heading}>
      <h2 id={ids.heading} className="point-pilot-section-title">
        Add an event
      </h2>
      {/* noValidate: the checks below explain the sign rules, which the browser's can't. */}
      <form className="point-pilot-form" noValidate onSubmit={handleSubmit}>
        <div className="point-pilot-field">
          <label htmlFor={ids.kind}>Kind</label>
          <select
            id={ids.kind}
            value={kind}
            onChange={(e) => {
              setKind(e.target.value as ManualEventKind);
              setPointsInvalid(false);
            }}
          >
            {MANUAL_EVENT_KINDS.map((k) => (
              <option key={k} value={k}>
                {EVENT_KIND_LABEL[k]}
              </option>
            ))}
          </select>
        </div>

        <div className="point-pilot-field">
          <label htmlFor={ids.points}>{kind === "adjust" ? "Points (+ or −)" : "Points"}</label>
          <input
            id={ids.points}
            ref={pointsRef}
            type="text"
            // Adjust needs a minus key, which a numeric keypad may lack.
            inputMode={kind === "adjust" ? "text" : "numeric"}
            autoComplete="off"
            value={points}
            onChange={(e) => setPoints(e.target.value)}
            aria-invalid={pointsInvalid || undefined}
            aria-describedby={`${ids.pointsHint}${pointsInvalid ? ` ${ids.pointsError}` : ""}`}
          />
          <p id={ids.pointsHint} className="point-pilot-hint">
            {MANUAL_KIND_HINT[kind]}
            {preview !== null && ` Recorded as ${formatSignedPoints(preview)} ${currencyName}.`}
          </p>
          {pointsInvalid && (
            <p id={ids.pointsError} className="point-pilot-field-error">
              {pointsError(kind)}
            </p>
          )}
        </div>

        <div className="point-pilot-field">
          <label htmlFor={ids.date}>Date and time</label>
          <input
            id={ids.date}
            ref={dateRef}
            type="datetime-local"
            value={occurredAt}
            onChange={(e) => setOccurredAt(e.target.value)}
            aria-invalid={dateInvalid || undefined}
            aria-describedby={`${ids.dateHint}${dateInvalid ? ` ${ids.dateError}` : ""}`}
          />
          <p id={ids.dateHint} className="point-pilot-hint">
            In your local time.
          </p>
          {dateInvalid && (
            <p id={ids.dateError} className="point-pilot-field-error">
              Enter a date and time.
            </p>
          )}
        </div>

        <div className="point-pilot-field point-pilot-field-wide">
          <label htmlFor={ids.note}>Note (optional)</label>
          <input
            id={ids.note}
            type="text"
            autoComplete="off"
            value={note}
            onChange={(e) => setNote(e.target.value)}
          />
        </div>

        <div className="point-pilot-form-actions">
          <button type="submit" className="point-pilot-button" aria-disabled={create.isPending}>
            {create.isPending ? "Adding…" : "Add event"}
          </button>
          {/* Always mounted, so screen readers announce the text when it appears. */}
          <p
            className={`point-pilot-form-status${outcome === "held" ? " point-pilot-form-held" : ""}`}
            role="status"
          >
            {outcome === "recorded" && "Event added."}
            {outcome === "held" && (
              <>
                {heldText}{" "}
                <Link to="/review" className="point-pilot-link">
                  Resolve it in the review queue
                </Link>
              </>
            )}
          </p>
        </div>
        {serverError}
      </form>
    </section>
  );
}

interface UndoFeedback {
  text: string;
  error: boolean;
  /** The undo reversed a review decision, whose item is back in the queue. */
  reopened?: boolean;
}

function undoErrorText(error: unknown): string {
  if (isStatus(error, 409)) {
    return "This event was already undone, perhaps in another tab. The list has been refreshed.";
  }
  if (isStatus(error, 404)) {
    return "That event is no longer on this account. The list has been refreshed.";
  }
  if (isStatus(error, 422)) {
    return `Couldn't undo the event. ${apiMessages(error, "The API refused it.").join(" ")}`;
  }
  return `Couldn't undo the event. ${NO_API}`;
}

function confirmText(event: LedgerEventRead): string {
  // Undo reverses the whole operation. A review decision is the widest one: it can include a
  // transfer's legs and offset adjusts on other accounts, so it is checked first.
  if (event.review_item_id !== null) {
    return (
      "Undo this review decision? Every event it wrote is reversed, on every account it touched, " +
      "not just this one. The originals stay in the ledger, and the review item goes back to the " +
      "review queue to be decided again."
    );
  }
  return isTransferLeg(event)
    ? "Undo this transfer? Both legs are reversed, on both accounts. The originals stay in the ledger."
    : `Undo this ${describeEvent(event)}? A reversal is added; the original stays in the ledger.`;
}

function KindCell({
  event,
  byId,
  undone,
}: {
  event: LedgerEventRead;
  byId: Map<number, LedgerEventRead>;
  undone: boolean;
}) {
  let detail: ReactNode = null;
  if (event.reverses_event_id !== null) {
    const target = byId.get(event.reverses_event_id);
    detail = target
      ? `Undoes the ${describeEvent(target)}`
      : // On a page not loaded yet; its id is all there is to go on.
        `Undoes event ${event.reverses_event_id}`;
  }

  return (
    <td>
      {EVENT_KIND_LABEL[event.kind]}
      {/* Spaces so screen readers don't run the words together. */}
      {undone && <> <span className="point-pilot-badge">Undone</span></>}
      {detail && <> <span className="point-pilot-detail">{detail}</span></>}
    </td>
  );
}

function EventsTable({
  events,
  canUndo,
  undoingId,
  onUndo,
  bodyRef,
}: {
  events: LedgerEventRead[];
  canUndo: boolean;
  undoingId: number | null;
  onUndo: (event: LedgerEventRead) => void;
  bodyRef: Ref<HTMLTableSectionElement>;
}) {
  const captionId = useId();
  const byId = useMemo(() => new Map(events.map((e) => [e.id, e])), [events]);
  // Reversals are dated when they're made, so they sort above what they undo and are loaded
  // first; an event whose reversal is on a later page is the rare exception.
  const undone = useMemo(() => undoneEventIds(events), [events]);

  return (
    // Focusable so keyboard users can scroll the table sideways on a narrow screen.
    <div className="point-pilot-table-wrap" tabIndex={0} role="region" aria-labelledby={captionId}>
      <table className="point-pilot-table point-pilot-ledger-table">
        <caption id={captionId}>Events, newest first</caption>
        <thead>
          <tr>
            <th scope="col">Date</th>
            <th scope="col">Kind</th>
            <th scope="col" className="point-pilot-num">
              Points
            </th>
            <th scope="col">Note</th>
            {canUndo && (
              <th scope="col">
                <span className="point-pilot-sr-only">Actions</span>
              </th>
            )}
          </tr>
        </thead>
        <tbody ref={bodyRef}>
          {events.map((e) => {
            const isUndone = undone.has(e.id);
            return (
              // tabIndex so Load more can move focus to the first row it added.
              <tr key={e.id} className={isUndone ? "point-pilot-undone" : undefined} tabIndex={-1}>
                <th scope="row">
                  <time dateTime={e.occurred_at}>{formatOccurredAt(e.occurred_at)}</time>
                </th>
                <KindCell event={e} byId={byId} undone={isUndone} />
                <td className={`point-pilot-num${e.points < 0 ? " point-pilot-neg" : ""}`}>
                  {formatSignedPoints(e.points)}
                </td>
                <td className={e.note ? undefined : "point-pilot-muted"}>{e.note ?? "No note"}</td>
                {canUndo && (
                  <td>
                    {e.kind !== "reversal" && !isUndone && (
                      <button
                        type="button"
                        className="point-pilot-link"
                        disabled={undoingId !== null}
                        onClick={() => onUndo(e)}
                      >
                        {undoingId === e.id ? "Undoing…" : "Undo"}{" "}
                        {/* The space sits outside the span: name computation trims a span's own. */}
                        <span className="point-pilot-sr-only">{describeEvent(e)}</span>
                      </button>
                    )}
                  </td>
                )}
              </tr>
            );
          })}
        </tbody>
      </table>
    </div>
  );
}

function EventsSection({ accountId }: { accountId: number }) {
  const events = useAccountEvents(accountId);
  const reverse = useReverseEvent(accountId);
  const [feedback, setFeedback] = useState<UndoFeedback | null>(null);
  const [undoingId, setUndoingId] = useState<number | null>(null);
  const feedbackRef = useRef<HTMLParagraphElement>(null);
  const headingId = useId();

  const loaded = useMemo(() => events.data?.pages.flatMap((p) => p.events) ?? [], [events.data]);

  // Load more can vanish after the last page, so focus would fall to <body>; the first new row
  // is where reading continues. Checked on every change to the list, as the fetch's promise can
  // settle before or after the rows render.
  const bodyRef = useRef<HTMLTableSectionElement>(null);
  const focusRowAt = useRef<number | null>(null);
  useEffect(() => {
    const index = focusRowAt.current;
    const row = index === null ? undefined : bodyRef.current?.rows[index];
    if (!row) return;
    focusRowAt.current = null;
    row.focus();
  }, [loaded]);

  async function loadMore() {
    // aria-disabled rather than disabled while fetching, so the button keeps focus; hence this guard.
    if (events.isFetchingNextPage) return;
    focusRowAt.current = loaded.length;
    const result = await events.fetchNextPage();
    // On failure focus stays on the button, next to the error, to try again.
    if (result.isError) focusRowAt.current = null;
  }

  // The Undo button that was pressed is gone once the list refreshes, so focus would fall to
  // <body>; the outcome message is the next sensible place.
  useEffect(() => {
    if (feedback) feedbackRef.current?.focus();
  }, [feedback]);

  function handleUndo(event: LedgerEventRead) {
    if (!window.confirm(confirmText(event))) return;
    setFeedback(null);
    setUndoingId(event.id);
    reverse.mutate(event.id, {
      onSuccess: ({ reversals }) => {
        const added = `Undone. ${reversals.length === 1 ? "A reversal was" : `${reversals.length} reversals were`} added.`;
        // Every event of the decision is now undone, which re-opens its item (the API's rule).
        const reopened = event.review_item_id !== null;
        setFeedback({
          text: reopened ? `${added} The review item is back in the queue to be decided again.` : added,
          error: false,
          reopened,
        });
      },
      onError: (error) => setFeedback({ text: undoErrorText(error), error: true }),
      onSettled: () => setUndoingId(null),
    });
  }

  let body: ReactNode;
  if (events.isPending) {
    body = (
      <div className="point-pilot-state" aria-busy="true">
        Loading events…
      </div>
    );
  } else if (events.data === undefined) {
    // Only a failed first load gets the full error screen; see refreshError for refetches.
    body = (
      <div className="point-pilot-state" role="alert">
        <b>Couldn't load the events.</b>
        <span>{NO_API}</span>
        <button type="button" className="point-pilot-link" onClick={() => events.refetch()}>
          Try again
        </button>
      </div>
    );
  } else if (loaded.length === 0) {
    body = (
      <div className="point-pilot-state">
        <b>No events yet.</b>
        <span>{USE_SAMPLE ? "This sample account has none." : "Add the first one above."}</span>
      </div>
    );
  } else {
    body = (
      <>
        <EventsTable
          events={loaded}
          canUndo={!USE_SAMPLE}
          undoingId={undoingId}
          onUndo={handleUndo}
          bodyRef={bodyRef}
        />
        {events.isFetchNextPageError && (
          <p className="point-pilot-refresh" role="alert">
            Couldn't load more events. {NO_API}
          </p>
        )}
        {events.hasNextPage && (
          <button
            type="button"
            className="point-pilot-button point-pilot-load-more"
            aria-disabled={events.isFetchingNextPage}
            onClick={loadMore}
          >
            {events.isFetchingNextPage ? "Loading more…" : "Load more events"}
          </button>
        )}
      </>
    );
  }

  // As on the other pages: a failed refetch keeps the last good list and says it may be stale.
  const refreshError = events.isRefetchError && (
    <p className="point-pilot-refresh" role="alert">
      Couldn't refresh the events; showing the last ones loaded.{" "}
      <button type="button" className="point-pilot-link" onClick={() => events.refetch()}>
        Try again
      </button>
    </p>
  );

  return (
    <section className="point-pilot-ledger-section" aria-labelledby={headingId}>
      <h2 id={headingId} className="point-pilot-section-title">
        Events
      </h2>
      {refreshError}
      {feedback && (
        <p
          ref={feedbackRef}
          tabIndex={-1}
          className={`point-pilot-feedback${feedback.error ? " point-pilot-warn" : ""}`}
          role={feedback.error ? "alert" : "status"}
        >
          {feedback.text}
          {feedback.reopened && (
            <>
              {" "}
              <Link to="/review" className="point-pilot-link">
                Decide it again in the review queue
              </Link>
            </>
          )}
        </p>
      )}
      {body}
    </section>
  );
}

function NotFound() {
  return (
    <div className="point-pilot-state">
      <span>There's no account at this address.</span>
      <Link to="/" className="point-pilot-link">
        Back to the dashboard
      </Link>
    </div>
  );
}

/** One account's ledger: its current points, a form to add an event, and its events. */
export default function LedgerPage() {
  const accountId = parseAccountId(useParams().accountId);
  const balances = useBalances();
  // Read, not fetched, here: EventsSection owns the query. A 404 from it is the only
  // trustworthy "no such account", since cached balances can predate a new account.
  const events = useAccountEvents(accountId ?? 0, accountId !== null);
  const account = balances.data?.accounts.find((a) => a.account_id === accountId);
  const notFound = accountId === null || isStatus(events.error, 404);

  const heading = notFound ? "Account not found" : (account?.program_name ?? "Account ledger");

  let summary: ReactNode = null;
  if (!notFound && account) {
    summary = <AccountSummary account={account} />;
  } else if (!notFound && balances.isError) {
    summary = <p className="point-pilot-sub">Couldn't load this account's current points.</p>;
  }

  // One <h1> in every state, so AppLayout's focus lands on it and stays when the text changes.
  return (
    <>
      <title>{`${heading} · Point Pilot`}</title>
      <header className="point-pilot-header">
        <h1 className="point-pilot-page-title" tabIndex={-1}>
          {heading}
        </h1>
        {summary}
      </header>
      {notFound || accountId === null ? (
        <NotFound />
      ) : (
        <>
          {USE_SAMPLE ? (
            <p className="point-pilot-note point-pilot-sample-note">
              Sample data is read only: adding and undoing events need the API.
            </p>
          ) : (
            <AddEventForm accountId={accountId} currencyName={account?.currency_name ?? "points"} />
          )}
          <EventsSection accountId={accountId} />
        </>
      )}
    </>
  );
}
