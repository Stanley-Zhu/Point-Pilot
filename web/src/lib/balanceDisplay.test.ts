import { describe, expect, it } from "vitest";
import type { AccountBalance } from "../api/balances";
import {
  daysUntil,
  expiryTag,
  formatAccountCount,
  formatPoints,
  sortAccounts,
  totalPoints,
} from "./balanceDisplay";

// Late evening local time: a naive timestamp diff would round toward the wrong day here.
const TODAY = new Date(2026, 11, 12, 23, 30);

function createAccount(overrides: Partial<AccountBalance> = {}): AccountBalance {
  return {
    account_id: 1,
    program_id: 1,
    program_name: "Test Program",
    program_kind: "bank",
    currency_name: "points",
    member_ref: null,
    status: "active",
    expires_at: null,
    expiry_rule: null,
    points: 1000,
    ...overrides,
  };
}

describe("daysUntil", () => {
  it("runs west of UTC, so the timezone tests below can actually fail", () => {
    const offsetMinutes = TODAY.getTimezoneOffset();

    expect(offsetMinutes).toBeGreaterThan(0);
  });

  it("returns zero for today's date regardless of the time of day", () => {
    const result = daysUntil("2026-12-12", TODAY);

    expect(result).toBe(0);
  });

  it("counts calendar days across a month boundary", () => {
    const result = daysUntil("2027-01-01", TODAY);

    expect(result).toBe(20);
  });

  it("is negative for a past date", () => {
    const result = daysUntil("2026-12-11", TODAY);

    expect(result).toBe(-1);
  });

  it("is not shifted by a daylight saving change in between", () => {
    const march = new Date(2027, 2, 1, 12);

    const result = daysUntil("2027-04-01", march);

    expect(result).toBe(31);
  });
});

describe("expiryTag", () => {
  it("returns no tag when the account has no expiry date", () => {
    const account = createAccount({ expires_at: null });

    const tag = expiryTag(account, TODAY);

    expect(tag).toBeNull();
  });

  it("returns no tag 91 days out", () => {
    const account = createAccount({ expires_at: "2027-03-13" });

    const tag = expiryTag(account, TODAY);

    expect(tag).toBeNull();
  });

  it("shows an unwarned tag exactly 90 days out", () => {
    const account = createAccount({ expires_at: "2027-03-12" });

    const tag = expiryTag(account, TODAY);

    expect(tag).toEqual({ text: "Expires in 90 days", warn: false });
  });

  it("does not warn 31 days out", () => {
    const account = createAccount({ expires_at: "2027-01-12" });

    const tag = expiryTag(account, TODAY);

    expect(tag?.warn).toBe(false);
  });

  it("warns exactly 30 days out", () => {
    const account = createAccount({ expires_at: "2027-01-11" });

    const tag = expiryTag(account, TODAY);

    expect(tag).toEqual({ text: "Expires in 30 days", warn: true });
  });

  it("uses the singular for one day", () => {
    const account = createAccount({ expires_at: "2026-12-13" });

    const tag = expiryTag(account, TODAY);

    expect(tag?.text).toBe("Expires in 1 day");
  });

  it("says expires today on the expiry date", () => {
    const account = createAccount({ expires_at: "2026-12-12" });

    const tag = expiryTag(account, TODAY);

    expect(tag).toEqual({ text: "Expires today", warn: true });
  });

  it("asks to verify the balance the day after the expiry date", () => {
    const account = createAccount({ expires_at: "2026-12-11" });

    const tag = expiryTag(account, TODAY);

    expect(tag).toEqual({ text: "Past expiry date. Verify this balance.", warn: true });
  });

  it("appends the program's expiry rule to the past-expiry warning", () => {
    const account = createAccount({
      expires_at: "2026-12-11",
      expiry_rule: "18 months of inactivity",
    });

    const tag = expiryTag(account, TODAY);

    expect(tag?.text).toBe("Past expiry date (18 months of inactivity). Verify this balance.");
  });

  it("does not warn about a past expiry date on a closed account", () => {
    const account = createAccount({ status: "closed", expires_at: "2026-12-11" });

    const tag = expiryTag(account, TODAY);

    expect(tag).toBeNull();
  });

  it("appends the program's expiry rule", () => {
    const account = createAccount({
      expires_at: "2027-01-01",
      expiry_rule: "18 months of inactivity",
    });

    const tag = expiryTag(account, TODAY);

    expect(tag?.text).toBe("Expires in 20 days (18 months of inactivity)");
  });
});

describe("sortAccounts", () => {
  it("orders open accounts by points, highest first", () => {
    const small = createAccount({ account_id: 1, points: 100 });
    const large = createAccount({ account_id: 2, points: 5000 });

    const sorted = sortAccounts([small, large]);

    expect(sorted.map((a) => a.account_id)).toEqual([2, 1]);
  });

  it("puts closed accounts last even when they hold more points", () => {
    const closed = createAccount({ account_id: 1, status: "closed", points: 90000 });
    const open = createAccount({ account_id: 2, points: 10 });

    const sorted = sortAccounts([closed, open]);

    expect(sorted.map((a) => a.account_id)).toEqual([2, 1]);
  });

  it("sorts negative balances below zero balances", () => {
    const negative = createAccount({ account_id: 1, points: -1500 });
    const zero = createAccount({ account_id: 2, points: 0 });

    const sorted = sortAccounts([negative, zero]);

    expect(sorted.map((a) => a.account_id)).toEqual([2, 1]);
  });

  it("breaks ties by program name", () => {
    const united = createAccount({ account_id: 1, program_name: "United", points: 500 });
    const delta = createAccount({ account_id: 2, program_name: "Delta", points: 500 });

    const sorted = sortAccounts([united, delta]);

    expect(sorted.map((a) => a.account_id)).toEqual([2, 1]);
  });

  it("breaks ties within the same program by account id", () => {
    const later = createAccount({ account_id: 7, points: 500 });
    const earlier = createAccount({ account_id: 3, points: 500 });

    const sorted = sortAccounts([later, earlier]);

    expect(sorted.map((a) => a.account_id)).toEqual([3, 7]);
  });

  it("does not mutate its input", () => {
    const accounts = [createAccount({ account_id: 1, points: 1 }), createAccount({ account_id: 2, points: 2 })];

    sortAccounts(accounts);

    expect(accounts.map((a) => a.account_id)).toEqual([1, 2]);
  });
});

describe("formatting", () => {
  it("groups thousands in points", () => {
    const text = formatPoints(84200);

    expect(text).toBe("84,200");
  });

  it("keeps the sign of a negative balance", () => {
    const text = formatPoints(-1500);

    expect(text).toBe("-1,500");
  });

  it("uses the singular for one account", () => {
    const text = formatAccountCount(1);

    expect(text).toBe("1 account");
  });

  it("uses the plural for several accounts", () => {
    const text = formatAccountCount(3);

    expect(text).toBe("3 accounts");
  });

  it("totals points including negative balances", () => {
    const accounts = [createAccount({ points: 1000 }), createAccount({ points: -250 })];

    const total = totalPoints(accounts);

    expect(total).toBe(750);
  });
});
