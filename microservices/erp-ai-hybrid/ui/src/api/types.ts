/** Wire shapes returned by api-gateway. Kept close to the Java/Python DTOs on purpose:
 *  when a field here is optional it is because the service genuinely may omit it. */

export interface LoginResponse {
  token: string;
}

/* ---- customer-service ------------------------------------------------------ */

/** Membership tier. The rate is a property of the tier, not of the customer record —
 *  STANDARD 0 %, SILVER 5 %, GOLD 10 % — so the console never computes it. */
export type Tier = 'STANDARD' | 'SILVER' | 'GOLD';

/** There are two. A closed/deleted state does not exist, so the console must not
 *  offer one: the only lever an operator has is suspension. */
export type CustomerStatus = 'ACTIVE' | 'SUSPENDED';

export interface Customer {
  id: number;
  name: string;
  email: string;
  tier: Tier;
  status: CustomerStatus;
  creditLimit: number;
  outstanding: number;
  availableCredit: number;
  discountRate: number;
}

/** The answer to `POST /customers/{id}/credit/check` — the same decision the
 *  place-order saga gets, asked without placing anything. */
export interface CreditDecision {
  approved: boolean;
  availableCredit: number;
  discountRate: number;
  reason: string;
}

/* ---- product-service ------------------------------------------------------- */

export interface Product {
  sku: string;
  name: string | null;
  description: string | null;
  category: string | null;
  price: number;
  taxRate: number;
  active: boolean;
}

/** `POST /products/{sku}/quote` — priced by the catalog, not by the caller. */
export interface LineQuote {
  sku: string;
  quantity: number;
  unitPrice: number;
  discountRate: number;
  lineSubtotal: number;
  taxRate: number;
  taxAmount: number;
  lineTotal: number;
}

/* ---- inventory-service (flat contract) ------------------------------------- */

export interface StockLine {
  sku: string;
  warehouse: string;
  quantity: number;
  reserved: number;
  available: number;
  reorderThreshold: number;
  lowStock: boolean;
}

/** A hold, not a removal: available drops, on-hand does not. `expiresAt` is what the TTL
 *  sweeper watches — an abandoned hold releases itself rather than stranding the stock. */
export interface Reservation {
  id: number;
  sku: string;
  quantity: number;
  orderId: string | null;
  status: string;
  createdAt: string;
  expiresAt: string;
}

/** `GET /stock/{sku}/ledger`. The flat movement log — present at any ERP_DEPTH,
 *  unlike the Phase-5 material documents below. */
export interface StockMovement {
  id: number;
  sku: string;
  quantity: number;
  type: string;
  refId: string | null;
  at: string;
}

/* ---- order-service --------------------------------------------------------- */

/** Mirrors the OrderStatus enum. CREATED is transient — an order is persisted under it
 *  only long enough to own its reservations, and `place` returns CONFIRMED. */
export type OrderStatus =
  | 'CREATED' | 'CONFIRMED' | 'PICKING' | 'PACKED' | 'SHIPPED' | 'DELIVERED' | 'CANCELLED';

export interface OrderLine {
  sku: string;
  quantity: number;
  unitPrice: number;
  discountRate: number;
  lineSubtotal: number;
  reservationId: number | null;
}

export interface Order {
  id: number;
  customerId: number;
  status: OrderStatus;
  subtotal: number;
  discount: number;
  tax: number;
  shipping: number;
  total: number;
  createdAt: string;
  lines: OrderLine[];
}

export interface PlaceOrderRequest {
  customerId: number;
  lines: Array<{ sku: string; quantity: number }>;
}

/* ---- inventory-service (Phase 5 ledger) ------------------------------------ */

/** Phase 5. Absent under ERP_DEPTH=thin, which answers 501 rather than zeroes. */
export interface StockPosition {
  sku: string;
  plant: string;
  onHand: number;
  reserved: number;
  available: number;
  unavailable: number;
  uom: string;
}

export type StockType = 'UNRESTRICTED' | 'QUALITY_INSPECTION' | 'BLOCKED';

export interface StockSegment {
  sku: string;
  bin: string;
  batch: string | null;
  stockType: StockType;
  onHand: number;
  reserved: number;
  available: number;
}

export type Indicator = 'DEBIT' | 'CREDIT';

export interface MovementLine {
  sku: string;
  quantity: number;
  uom: string;
  indicator: Indicator;
}

export interface MovementRequest {
  movementType: number;
  sourceClass: 'MANUAL';
  createdBy: string;
  reason?: string;
  lines: MovementLine[];
}

export interface DocumentLine extends MovementLine {
  plant: string;
  storageLocation: string;
  bin: string;
  batch: string | null;
  stockType: StockType;
}

export interface MaterialDocument {
  number: string;
  movementType: number;
  sourceClass: string;
  reason: string | null;
  createdBy: string;
  decisionId: string | null;
  postedAt: string;
  /** Set when this document exists to undo another one. */
  reversalOf: string | null;
  lines: DocumentLine[];
}

export interface CountRequest {
  sku: string;
  counted: number;
  reason?: string;
  sourceClass: 'MANUAL';
  by: string;
}

/** A recount. `variance` and `differenceDocument` appear once a count has been
 *  recorded — a raised-but-uncounted document has neither. */
export interface CountDocument {
  number: string;
  sku: string;
  bin: string;
  batch: string | null;
  stockType: StockType;
  bookQuantity: number;
  countedQuantity: number | null;
  uom: string;
  status: string;
  reason: string;
  sourceClass: string;
  decisionId: string | null;
  differenceDocument: string | null;
  variance: number | null;
}

export type BatchStatus = 'UNRESTRICTED' | 'QUARANTINED' | 'RELEASED' | 'BLOCKED';

export interface Batch {
  number: string;
  sku: string;
  expiresOn: string;
  status: BatchStatus;
  restrictionReason: string | null;
}

export interface ExposureAssessment {
  action: string;
  accumulatedDegreeMinutes: number | null;
  budgetDegreeMinutes: number | null;
  document: string | null;
}

/* ---- llm-gateway ----------------------------------------------------------- */

/** Class B — net-new capability, no non-AI equivalent. */
export interface AssistResponse {
  answer?: string;
  sources?: Array<{ title?: string; id?: string } | string>;
  degraded?: boolean;
  reason?: string;
}

/** Architecture B — the async submit returns a correlation id, not an answer. */
export interface AssistSubmission {
  requestId: string;
  status: string;
}

/** The poll. Still PENDING while the worker has not published a result — the gateway
 *  answers 202 with this shape, which is a 2xx, so it arrives as data rather than as
 *  an error. `status` is what distinguishes it from a finished answer. */
export type AssistPoll = AssistResponse & { requestId?: string; status?: string };

/** Class A′ — the same information goal as an order read, reached through the AI path. */
export interface NlLookupResponse {
  answer?: string;
  order?: Pick<Order, 'id' | 'status' | 'total'>;
  degraded?: boolean;
  hint?: string;
}
