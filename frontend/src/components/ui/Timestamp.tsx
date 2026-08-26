"use client";

import { useSyncExternalStore } from "react";
import { formatTimestamp } from "@/lib/format";

// Stable references so React never re-subscribes. Nothing to listen to here:
// "am I on the client" changes exactly once, at hydration.
const subscribe = () => () => {};
const onClient = () => true;
const onServer = () => false;

/**
 * A timestamp shown in the reader's own timezone.
 *
 * The server runs in UTC and the reader may not — this browser reports
 * Africa/Kampala, three hours ahead — so formatting straight to local time
 * during SSR mismatches on hydration. `suppressHydrationWarning` would silence
 * that warning by *keeping the server's text*, which leaves the wrong time on
 * screen: a worse outcome than the warning it hides.
 *
 * useSyncExternalStore renders UTC for the server pass and the hydrating pass,
 * so the two agree, then re-renders in local time. The `title` keeps the exact
 * original value reachable either way.
 */
export function Timestamp({ iso, className }: { iso: string; className?: string }) {
  const hydrated = useSyncExternalStore(subscribe, onClient, onServer);

  return (
    <time dateTime={iso} title={iso} className={className}>
      {formatTimestamp(iso, hydrated ? undefined : "UTC")}
    </time>
  );
}
