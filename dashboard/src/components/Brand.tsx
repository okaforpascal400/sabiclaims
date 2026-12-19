import { ShieldCheck } from "lucide-react";

export const PRODUCT = "SabiClaims";
// The fictional insurer whose claims the demo works through.
export const DEMO_INSURER = "Demo insurer: UnderCover Travel Insurance";

// SabiClaims' mark and name, with the demo's insurer beneath, as the header and
// the sign-in page show them.
export function Brand() {
  return (
    <>
      <ShieldCheck />
      <span className="brand-name">
        {PRODUCT}
        <span className="brand-insurer">{DEMO_INSURER}</span>
      </span>
    </>
  );
}
