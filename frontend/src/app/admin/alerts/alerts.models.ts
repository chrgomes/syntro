export type AlertKind = 'above' | 'below' | 'move';

export interface PriceAlert {
  id: number;
  ticker: string;
  kind: AlertKind;
  /** A price, or a percentage for a day's move. */
  threshold: number;
  repeat: boolean;
  active: boolean;
  /** False while the price is past the level, waiting to come back before it can fire again. */
  armed: boolean;
  note: string;
  createdAt: string;
  triggeredAt: string | null;
  timesTriggered: number;
  lastPrice: number | null;
  lastChange: number | null;
  checkedAt: string | null;
}

export interface NewAlert {
  ticker: string;
  kind: AlertKind;
  threshold: number;
  repeat: boolean;
  note: string;
}

export interface AppNotification {
  id: number;
  kind: 'alert' | 'order' | 'calendar';
  title: string;
  body: string;
  link: string;
  createdAt: string;
  read: boolean;
}

export interface CheckResult {
  orders: number;
  alerts: number;
  filled: number;
  rejected: number;
  expired: number;
  fired: number;
  notifications: number;
  emailed: number;
  failed: { ticker: string; error: string }[];
  at: string;
}

export interface CheckerStatus {
  enabled: boolean;
  running: boolean;
  interval: number;
  lastRun: string | null;
  nextRun: string | null;
  lastResult: CheckResult | null;
  lastError: string | null;
  /** Whether new notifications are emailed (SMTP and a recipient are set). */
  email: boolean;
}
