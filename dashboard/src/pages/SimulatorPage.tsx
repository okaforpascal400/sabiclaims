import { useState } from "react";
import { Phone } from "../components/Phone";
import { PageHeader } from "../components/PageHeader";
import { StateMessage } from "../components/StateMessage";
import { UnlessViewOnly } from "../components/ViewOnly";
import { useLoad } from "../useLoad";
import { api } from "../api";

export const SIMULATOR_OFF =
  "The phone simulator is off while WhatsApp is set up, so it never reaches a real customer.";

// The phone simulator: a handler picks one of our customers and plays them on a
// phone, through the same path as Meta's webhook, in a chat marked as
// simulated. It's there only while WhatsApp isn't set up.
export function SimulatorPage() {
  const { data: mode, error } = useLoad(api.getWhatsAppMode);
  const header = (
    <PageHeader
      title="Phone simulator"
      lead="Play one of our customers on WhatsApp. Nothing here reaches a real customer."
    />
  );
  if (!mode)
    return (
      <>
        {header}
        <StateMessage error={error} />
      </>
    );
  if (!mode.simulator)
    return (
      <>
        {header}
        <StateMessage empty={SIMULATOR_OFF} />
      </>
    );
  return (
    <>
      {header}
      <UnlessViewOnly>
        <Simulator />
      </UnlessViewOnly>
    </>
  );
}

function Simulator() {
  const { data: customers, error } = useLoad(api.listSimulatorCustomers);
  const [chosen, setChosen] = useState("");
  if (!customers) return <StateMessage error={error} />;
  const customer =
    customers.find((each) => each.customer_id === chosen) ?? customers.at(0);
  if (!customer) return <StateMessage empty="No customers to play yet." />;
  return (
    <div className="simulator">
      <label className="simulator-customer">
        Customer
        <select
          value={customer.customer_id}
          onChange={(event) => {
            setChosen(event.target.value);
          }}
        >
          {customers.map((each) => (
            <option key={each.customer_id} value={each.customer_id}>
              {each.name} ({each.phone})
            </option>
          ))}
        </select>
      </label>
      <Phone customer={customer} key={customer.customer_id} />
    </div>
  );
}
