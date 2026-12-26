export type CurrencyCode = "INR" | "USD" | "EUR" | "GBP" | (string & {});

export type PrincipalType = "USER" | "SUPER_ADMIN";

export type AccountType =
  | "BANK"
  | "CASH"
  | "WALLET"
  | "CREDIT_CARD"
  | "SAVINGS"
  | "OTHER";

export type TransactionType =
  | "INCOME"
  | "EXPENSE"
  | "TRANSFER"
  | "REFUND"
  | "ADJUSTMENT"
  | "REVERSAL";

export type ApprovalStatus =
  | "PROPOSED"
  | "PENDING_APPROVAL"
  | "APPROVED"
  | "REJECTED"
  | "EXPIRED"
  | "INVALIDATED"
  | "EXECUTING"
  | "COMPLETED"
  | "FAILED";

export type LifecycleStatus =
  | "ACTIVE"
  | "DELETION_REQUESTED"
  | "DELETION_PENDING"
  | "DELETING"
  | "DELETED";

export interface CursorPage<T> {
  items: T[];
  next_cursor: string | null;
  has_more: boolean;
  limit: number;
}

export interface ApiErrorDetail {
  code: string;
  message: string;
  request_id: string;
  details: Record<string, unknown>;
}

export interface ApiErrorEnvelope {
  error: ApiErrorDetail;
}
