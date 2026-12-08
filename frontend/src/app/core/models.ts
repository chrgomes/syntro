export interface Category { id: number; name: string; slug: string; }

export interface ArticleSummary {
  id: number;
  slug: string;
  title: string;
  excerpt: string;
  category: Category;
  author_name: string;
  author_role: string | null;
  featured: boolean;
  published_at: string | null;
  is_sample: boolean;
}

export interface ArticleDetail extends ArticleSummary {
  body: string;
  seo_title: string | null;
  seo_description: string | null;
  related: ArticleSummary[];
}

export interface ArticleAdmin extends ArticleDetail {
  published: boolean;
  category_id: number;
  created_at: string;
  updated_at: string;
}

export interface ArticleInput {
  title: string;
  slug: string | null;
  excerpt: string;
  body: string;
  category_id: number;
  author_name: string;
  author_role: string | null;
  featured: boolean;
  published: boolean;
  published_at: string | null;
  seo_title: string | null;
  seo_description: string | null;
}

export interface Page<T> { items: T[]; total: number; page: number; page_size: number; }

export interface Leader { id: number; name: string; role: string; bio: string; photo_url: string | null; }
export interface LeaderAdmin extends Leader { sort: number; published: boolean; }

export type SiteSettings = Record<SettingKey, string | null>;
export type SettingKey = 'office_address' | 'phone' | 'contact_email' | 'registration_status' | 'linkedin_url';
export const SETTING_LABELS: Record<SettingKey, string> = {
  office_address: 'Office address',
  phone: 'Phone',
  contact_email: 'Contact email',
  registration_status: 'Regulatory registration statement',
  linkedin_url: 'LinkedIn URL',
};

export const INQUIRY_CATEGORIES = ['Institutional inquiry', 'Business partnership', 'General inquiry'] as const;
export type InquiryCategory = typeof INQUIRY_CATEGORIES[number];

export interface InquiryInput {
  full_name: string;
  organization: string;
  email: string;
  category: InquiryCategory;
  subject: string;
  message: string;
  consent: boolean;
  website: string;
  form_token: string;
}

export const INQUIRY_STATUSES = [
  { value: 'new', label: 'New' },
  { value: 'in_review', label: 'In review' },
  { value: 'replied', label: 'Replied' },
  { value: 'closed', label: 'Closed' },
  { value: 'spam', label: 'Spam' },
] as const;
export type InquiryStatus = typeof INQUIRY_STATUSES[number]['value'];

export interface Inquiry {
  id: number;
  full_name: string;
  organization: string;
  email: string;
  category: string;
  subject: string;
  message: string;
  status: InquiryStatus;
  notes: string;
  consent_at: string;
  created_at: string;
  updated_at: string;
}
