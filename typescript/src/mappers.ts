import { isLosslessNumber, LosslessNumber } from "lossless-json";
import type { DeliveryProofV1, InvoiceV1, LineItem, ReceiptV1 } from "./types.js";

const decimalPattern = /^-?(0|[1-9][0-9]*)(\.[0-9]+)?([eE][+-]?[0-9]+)?$/u;

export interface DecimalValue {
  text: string;
}

export interface VeryfiLineItem {
  description: string | null;
  quantity: DecimalValue | null;
  price: DecimalValue | null;
  total: DecimalValue | null;
  sku: string | null;
}

export interface VeryfiDocument {
  id: bigint;
  invoiceNumber: string | null;
  purchaseOrderNumber: string | null;
  date: string | null;
  dueDate: string | null;
  currencyCode: string | null;
  subtotal: DecimalValue | null;
  tax: DecimalValue | null;
  tip: DecimalValue | null;
  discount: DecimalValue | null;
  total: DecimalValue | null;
  vendor: { name: string | null } | null;
  lineItems: VeryfiLineItem[] | null;
}

export interface VeryfiAnyDocument {
  id: bigint;
  deliveryDate: string | null;
  recipientName: string | null;
  signatureName: string | null;
  trackingNumber: string | null;
  deliveryStatus: string | null;
  lineItems: VeryfiLineItem[] | null;
}

export function decodeVeryfiDocument(value: unknown): VeryfiDocument {
  const record = objectRecord(value);
  return {
    id: providerId(record.id),
    invoiceNumber: nullableString(record.invoice_number, "invoice_number"),
    purchaseOrderNumber: nullableString(record.purchase_order_number, "purchase_order_number"),
    date: nullableString(record.date, "date"),
    dueDate: nullableString(record.due_date, "due_date"),
    currencyCode: nullableString(record.currency_code, "currency_code"),
    subtotal: decimalValue(record.subtotal, "subtotal"),
    tax: decimalValue(record.tax, "tax"),
    tip: decimalValue(record.tip, "tip"),
    discount: decimalValue(record.discount, "discount"),
    total: decimalValue(record.total, "total"),
    vendor: vendorValue(record.vendor),
    lineItems: providerLineItems(record.line_items),
  };
}

export function decodeVeryfiAnyDocument(value: unknown): VeryfiAnyDocument {
  const record = objectRecord(value);
  return {
    id: providerId(record.id),
    deliveryDate: nullableString(record.delivery_date, "delivery_date"),
    recipientName: nullableString(record.recipient_name, "recipient_name"),
    signatureName: nullableString(record.signature_name, "signature_name"),
    trackingNumber: nullableString(record.tracking_number, "tracking_number"),
    deliveryStatus: nullableString(record.delivery_status, "delivery_status"),
    lineItems: providerLineItems(record.line_items),
  };
}

export function mapReceipt(document: VeryfiDocument): ReceiptV1 {
  return {
    merchant: document.vendor?.name ?? null,
    date: document.date,
    currency: document.currencyCode,
    subtotal: decimalString(document.subtotal),
    tax: decimalString(document.tax),
    tip: decimalString(document.tip),
    discount: decimalString(document.discount),
    total: decimalString(document.total),
    lineItems: mapLineItems(document.lineItems),
  };
}

export function mapInvoice(document: VeryfiDocument): InvoiceV1 {
  return {
    invoiceNumber: document.invoiceNumber,
    purchaseOrderNumber: document.purchaseOrderNumber,
    vendor: document.vendor?.name ?? null,
    date: document.date,
    dueDate: document.dueDate,
    currency: document.currencyCode,
    subtotal: decimalString(document.subtotal),
    tax: decimalString(document.tax),
    total: decimalString(document.total),
    lineItems: mapLineItems(document.lineItems),
  };
}

export function mapDeliveryProof(document: VeryfiAnyDocument): DeliveryProofV1 {
  return {
    deliveryDate: document.deliveryDate,
    recipientName: document.recipientName,
    signatureName: document.signatureName,
    trackingNumber: document.trackingNumber,
    deliveryStatus: document.deliveryStatus,
    lineItems: mapLineItems(document.lineItems),
  };
}

function mapLineItems(items: VeryfiLineItem[] | null): LineItem[] {
  return (items ?? []).map((item) => ({
    description: item.description,
    quantity: decimalNumber(item.quantity),
    unitPrice: decimalString(item.price),
    total: decimalString(item.total),
    sku: item.sku,
  }));
}

function decimalString(value: DecimalValue | null): string | null {
  return value?.text ?? null;
}

function decimalNumber(value: DecimalValue | null): LosslessNumber | null {
  return value === null ? null : new LosslessNumber(value.text);
}

function providerLineItems(value: unknown): VeryfiLineItem[] | null {
  if (value === undefined || value === null) {
    return null;
  }
  if (!Array.isArray(value)) {
    throw new TypeError("line_items must be an array");
  }
  return value.map((entry) => {
    const item = entry === null ? {} : objectRecord(entry);
    return {
      description: nullableString(item.description, "description"),
      quantity: decimalValue(item.quantity, "quantity"),
      price: decimalValue(item.price, "price"),
      total: decimalValue(item.total, "total"),
      sku: nullableString(item.sku, "sku"),
    };
  });
}

function vendorValue(value: unknown): { name: string | null } | null {
  if (value === undefined || value === null) {
    return null;
  }
  const vendor = objectRecord(value);
  return { name: nullableString(vendor.name, "name") };
}

function decimalValue(value: unknown, field: string): DecimalValue | null {
  if (value === undefined || value === null) {
    return null;
  }
  let text: string;
  if (typeof value === "string") {
    text = value;
  } else if (isLosslessNumber(value)) {
    text = value.toString();
  } else {
    throw new TypeError(`${field} must be a decimal`);
  }
  if (!decimalPattern.test(text)) {
    throw new TypeError(`${field} must be a decimal`);
  }
  return { text };
}

function nullableString(value: unknown, field: string): string | null {
  if (value === undefined || value === null) {
    return null;
  }
  if (typeof value !== "string") {
    throw new TypeError(`${field} must be a string`);
  }
  return value;
}

function providerId(value: unknown): bigint {
  if (value === undefined || value === null) {
    return 0n;
  }
  if (!isLosslessNumber(value) || !/^-?(0|[1-9][0-9]*)$/u.test(value.toString())) {
    throw new TypeError("id must be an integer");
  }
  const id = BigInt(value.toString());
  if (id < -9_223_372_036_854_775_808n || id > 9_223_372_036_854_775_807n) {
    throw new TypeError("id must fit in int64");
  }
  return id;
}

function objectRecord(value: unknown): Record<string, unknown> {
  if (typeof value !== "object" || value === null || Array.isArray(value) || isLosslessNumber(value)) {
    throw new TypeError("expected an object");
  }
  return value as Record<string, unknown>;
}
