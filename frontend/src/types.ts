export interface UserInfo {
  id: number;
  username: string;
  full_name: string;
  badge_number: string;
  role: "IO" | "ADMIN";
  preferred_language: string;
}

export interface CaseItem {
  id: number;
  crime_number: string;
  incident_date: string | null;
  station: string;
  district: string;
  description: string;
  status: string;
  folder_path: string | null;
  last_activity_at: string | null;
  counts: { files: number; cdr: number; ipdr: number; caf: number; bank: number };
}

export interface EvidenceFileItem {
  id: number;
  file_name: string;
  relative_path: string;
  file_size: number;
  sha256_hash: string;
  file_type: string;
  detected_record_type: string;
  override_record_type: string | null;
  effective_record_type: string;
  status: string;
  status_reason: string;
  rows_read: number;
  rows_imported: number;
  rows_rejected: number;
  import_summary: any;
}

export interface ChatMsg {
  id: number;
  role: "user" | "assistant";
  language: string;
  content: string;
  citations: string[];
  used_ocr: boolean;
  ocr_confidence_min: number | null;
  is_legal_advisory: boolean;
  model_version: string | null;
  suggested_doc_action?: { doc_type: string; language: string; prompt: string } | null;
  created_at: string;
}

export interface TemplateItem {
  id: number;
  name: string;
  doc_type: "REPORT" | "LETTER" | "EMAIL_DRAFT";
  language: string;
  body_text: string;
  placeholders: string[];
  original_filename?: string | null;
}

export interface GeneratedDocItem {
  id: number;
  doc_group_key: string;
  version: number;
  doc_type: string;
  title: string;
  language: string;
  pdf_sha256: string | null;
  docx_sha256: string | null;
  txt_sha256: string | null;
  has_pdf: boolean;
  has_docx: boolean;
  has_txt: boolean;
  source_files_included: boolean;
  disclaimer_included: boolean;
  generated_by: string;
  model_version: string | null;
  created_at: string;
}
