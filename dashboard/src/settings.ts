// Our settings as the backend gives them to the Settings page: the values in
// force, every change, and the models the claim agent may use.

// A setting for each measure the rule compares: accuracy and the grade as
// differences, cost and time per claim as fractions of the old value.
export interface MeasureSettings {
  accuracy: number;
  grade: number;
  cost_per_claim: number;
  seconds_per_claim: number;
}

export interface SettingsValues {
  approval_limit: number;
  objectives: { accuracy: number; grade: number };
  noise: MeasureSettings;
  tolerance: MeasureSettings;
  spending_limit: number;
  agents: number;
}

export interface Settings extends SettingsValues {
  number: number;
  changed_by: string | null;
  changed_at: string;
}

export interface ModelAllowed {
  model: string;
  reasoning_efforts: string[];
  // US dollars per million tokens.
  input_price: number;
  output_price: number;
}

export interface SettingsPage {
  current: Settings;
  changes: Settings[];
  models_allowed: ModelAllowed[];
}
