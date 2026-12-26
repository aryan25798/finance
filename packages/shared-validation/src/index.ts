import { z } from "zod";

export const DecimalMoneySchema = z
  .string()
  .regex(/^-?\d{1,15}(\.\d{1,4})?$/, "Amount must be a decimal string with up to 4 fractional digits");

export const CurrencyCodeSchema = z
  .string()
  .length(3)
  .regex(/^[A-Z]{3}$/, "Currency must be an ISO-4217 uppercase 3-letter code")
  .default("INR");

export const CursorPaginationParamsSchema = z.object({
  limit: z.number().int().min(1).max(100).default(30),
  cursor: z.string().min(1).max(2048).optional(),
});

export type CursorPaginationParams = z.infer<typeof CursorPaginationParamsSchema>;
