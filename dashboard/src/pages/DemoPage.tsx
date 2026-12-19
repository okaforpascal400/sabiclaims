import { useEffect, useRef, useState } from "react";
import { Link, Navigate } from "react-router";
import { Brand } from "../components/Brand";
import { FormError } from "../components/FormError";
import { PageHeader } from "../components/PageHeader";
import { viewTheDemo } from "../demo";
import { QUEUE, SIGN_IN } from "../paths";
import { useAction } from "../useAction";

// The demo's own address: it signs the visitor in as the view-only guest, in
// place of whoever was signed in here, and opens the queue, with no form.
export function DemoPage() {
  const demo = useAction(viewTheDemo);
  const [opened, setOpened] = useState(false);
  // Started once, though React runs a new page's effects twice in development.
  const started = useRef(false);
  useEffect(() => {
    if (started.current) return;
    started.current = true;
    void demo.run().then(setOpened);
  }, [demo]);

  if (opened) return <Navigate to={QUEUE} replace />;
  return (
    <main className="sign-in">
      <p className="brand">
        <Brand />
      </p>
      <section className="panel sign-in-panel">
        <PageHeader
          title="The UnderCover demo"
          lead="A view-only look at the claims platform."
        />
        {demo.error === undefined ? (
          <p className="muted">Opening the demo…</p>
        ) : (
          <>
            <FormError>{demo.error}</FormError>
            <p>
              <Link to={SIGN_IN}>Go to sign in</Link>
            </p>
          </>
        )}
      </section>
    </main>
  );
}
