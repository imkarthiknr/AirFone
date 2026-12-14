/** Types mirroring the AirFone API (api/app/schemas.py). */

export type PlanCategory = 'prepaid' | 'postpaid' | 'broadband';
export const PLAN_CATEGORIES: PlanCategory[] = ['prepaid', 'postpaid', 'broadband'];
export type Role = 'customer' | 'admin';
export type Satisfaction = 'excellent' | 'good' | 'average' | 'bad';

export interface Plan {
  id: number;
  category: PlanCategory;
  name: string;
  price: number;
  validity_days: number;
  data: string;
  calls: string | null;
  sms: string | null;
  speed: string | null;
  post_fup_speed: string | null;
  is_popular: boolean;
  /** Family plans: how many other AirFone postpaid numbers can share the pack. */
  family_members?: number;
  /** Price divided by validity, in rupees. */
  cost_per_day: number;
  /** null when data is unlimited. */
  data_gb_per_day: number | null;
  data_gb_total: number | null;
}

export interface Customer {
  id: number;
  mobile_no: string;
  name: string;
  dob: string;
  email: string;
  occupation: string;
  aadhaar_masked: string;
  house_no: string;
  street: string;
  city: string;
  state: string;
  pincode: string;
  connection_type: PlanCategory;
  is_active: boolean;
  created_at: string;
  auto_renew: boolean;
  /** The card kept for auto-renew (brand and last four digits only). */
  autopay_card_brand: string | null;
  autopay_card_last4: string | null;
}

export interface RegisterRequest {
  name: string;
  dob: string;
  email: string;
  password: string;
  occupation: string;
  aadhaar: string;
  house_no: string;
  street: string;
  city: string;
  state: string;
  pincode: string;
  connection_type: PlanCategory;
}

export interface Payment {
  reference: string;
  amount: number;
  card_brand: string;
  card_last4: string;
  created_at: string;
}

export interface Bill {
  id: number;
  invoice_no: string;
  category: PlanCategory;
  plan_name: string;
  benefits: string;
  amount: number;
  start_date: string;
  end_date: string;
  auto_renewed: boolean;
  created_at: string;
  payment: Payment | null;
}

export interface CardDetails {
  cardholder_name: string;
  number: string;
  exp_month: number;
  exp_year: number;
  cvv: string;
}

export interface AccountSummary {
  customer: Customer;
  active_bill: Bill | null;
  /** A pack bought ahead that starts when the current one ends. */
  queued_bill: Bill | null;
  days_left: number | null;
  total_spent: number;
  recharge_count: number;
  open_tickets: number;
  family_role?: FamilyRole;
  /** The family plan owner's name, when the pack in use is shared from them. */
  shared_by?: string | null;
}

export interface Ticket {
  id: number;
  ticket_no: string;
  description: string;
  assigned_to: string;
  status: 'open' | 'resolved';
  response: string | null;
  responded_at: string | null;
  created_at: string;
}

export interface AdminTicket extends Ticket {
  customer_name: string;
  customer_email: string;
  customer_mobile: string;
}

export interface Feedback {
  id: number;
  name: string;
  email: string;
  satisfaction: Satisfaction;
  comments: string | null;
  created_at: string;
}

export interface Notification {
  id: number;
  channel: 'email' | 'sms';
  recipient: string;
  subject: string;
  body: string;
  delivered: boolean;
  created_at: string;
}

export interface Page<T> {
  items: T[];
  total: number;
  page: number;
  size: number;
  pages: number;
}

export interface AdminStats {
  customers_by_type: Record<PlanCategory, number>;
  open_tickets: number;
  revenue_this_month: number;
  recharges_this_month: number;
  feedback_breakdown: Partial<Record<Satisfaction, number>>;
}

export interface BillingReportRow {
  invoice_no: string;
  mobile_no: string;
  customer_name: string;
  email: string;
  category: PlanCategory;
  plan_name: string;
  amount: number;
  start_date: string;
}

export interface BillingReport {
  start: string;
  end: string;
  category: PlanCategory | null;
  rows: BillingReportRow[];
  total_amount: number;
  count: number;
}

export type UsageKind = 'data' | 'calls' | 'sms';

export interface Meter {
  kind: UsageKind;
  label: string;
  /** MB for data, minutes for calls, messages for SMS. */
  unit: string;
  /** Daily allowances reset at midnight; the rest count over the whole pack. Add-on data is
   * used once the pack's own data runs out. */
  period: 'today' | 'pack' | 'addon';
  used: number;
  /** null when unlimited. */
  limit: number | null;
  percent: number | null;
  pack_used: number;
}

export interface Usage {
  bill: Bill | null;
  meters: Meter[];
  /** True on the demo server, where usage can be added by hand. */
  can_simulate: boolean;
}

export interface UsageRecorded extends Usage {
  /** Alerts this usage set off (also sent by e-mail and SMS). */
  alerts: string[];
}

export interface Need {
  data_gb_per_day: number;
  call_min_per_day: number;
  sms_per_day: number;
}

export interface Recommendation {
  plan: Plan;
  /** False when no plan covers the need; the plan is then the closest one. */
  fits: boolean;
  reasons: string[];
  monthly_cost: number;
  alternatives: Plan[];
  need: Need;
}

export interface MyRecommendation {
  days_of_history: number;
  recommendation: Recommendation | null;
  current_plan_name: string | null;
  current_monthly_cost: number | null;
}

export interface JobRunResult {
  /** False when another run was already in progress, so nothing ran this time. */
  ran: boolean;
  renewed: number;
  renewal_failed: number;
  reminders: number;
  emails_retried: number;
}

export interface DemoAccount {
  label: string;
  mobile_no: string;
  password: string;
  connection_type: PlanCategory;
}

export interface Meta {
  version: string;
  demo_mode: boolean;
  /** True when data is kept in a lasting database (Postgres or MySQL), not a throwaway file. */
  persistent_storage: boolean;
  /** Sentry DSN for browser error tracking (public by design); null when it is off. */
  sentry_dsn: string | null;
  environment: string;
  demo_accounts: DemoAccount[];
  demo_admin: { username: string; password: string } | null;
}

export interface AdminProfile {
  id: number;
  username: string;
  totp_enabled: boolean;
  recovery_codes_left: number;
}

/** One device where an account is signed in. */
export interface SignedInSession {
  id: number;
  device: string;
  ip: string;
  created_at: string;
  last_used_at: string;
  current: boolean;
}

export interface TwoStepSetup {
  secret: string;
  otpauth_uri: string;
  /** PNG QR code as a data: URI. */
  qr_code: string;
}

export interface AuditEvent {
  id: number;
  created_at: string;
  action: string;
  actor_type: 'customer' | 'admin' | 'anonymous';
  actor_label: string;
  ip: string;
  device: string;
  detail: string;
  description: string;
}

/** One day of the customer's own usage (zeros on days without any). */
export interface UsageDay {
  /** ISO date. */
  day: string;
  data_mb: number;
  call_min: number;
  sms: number;
}

export interface AddonPack {
  id: number;
  name: string;
  data_mb: number;
  price: number;
}

export interface AddonPurchase {
  id: number;
  invoice_no: string;
  name: string;
  data_mb: number;
  amount: number;
  created_at: string;
}

export interface Addons {
  packs: AddonPack[];
  /** False with no active pack, or when its data is unlimited. */
  can_top_up: boolean;
  purchases: AddonPurchase[];
}

export type FamilyRole = 'owner' | 'member' | 'invited' | 'none';

export interface FamilyMember {
  id: number;
  name: string;
  mobile_no: string;
  status: 'owner' | 'invited' | 'active';
  joined_at: string | null;
  /** Data used on the current pack, in MB. */
  data_used_mb: number;
}

export interface Family {
  role: FamilyRole;
  owner_name: string | null;
  plan_name: string | null;
  /** False when the owner's current pack isn't a family plan. */
  pack_active: boolean;
  /** How many members the owner's plan can share with. */
  slots: number;
  members: FamilyMember[];
}
