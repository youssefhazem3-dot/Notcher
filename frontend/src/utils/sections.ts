export interface SectionReply {
  problem: "" | "busy" | "blocked" | "fatal";
  problem_reason: string;
  retry_after?: number | null;
}

interface SectionRun {
  ids: string[];
  /** How many to send at once, and the size at which a refused section is given up on. */
  size: number;
  smallest: number;
  /** What one id is, for the messages: "line", "picture". */
  noun: string;
  /** Sends one section and keeps its result. `whole` is false once a refused section was split.
   *  Returns the reply and how many ids the AI left out, or a sentence saying why to end early. */
  send: (ids: string[], whole: boolean) => Promise<{ reply: SectionReply; missed: number } | string>;
  stopped: () => boolean;
  onNote: (note: string) => void;
}

const sleep = (ms: number) => new Promise((r) => window.setTimeout(r, ms));

/**
 * Works through a long list with a text model: waits when it is busy, and halves sections it
 * refuses so one sentence does not cost the rest. Resolves to null when stopped by the user.
 */
export async function runInSections({ ids, size, smallest, noun, send, stopped, onNote }: SectionRun) {
  const total = ids.length;
  const queue: { ids: string[]; whole: boolean }[] = [];
  for (let i = 0; i < total; i += size) queue.push({ ids: ids.slice(i, i + size), whole: true });
  let handled = 0;
  let skipped = 0;
  let busyTries = 0;
  let reason = "";
  const here = () => `${noun} ${handled + 1} of ${total}`;

  while (queue.length > 0) {
    const part = queue[0];
    onNote(`Directing ${here()}...`);
    let sent: Awaited<ReturnType<typeof send>>;
    try {
      sent = await send(part.ids, part.whole);
    } catch (err) {
      sent = `Stopped at ${here()}: ${err instanceof Error ? err.message : "the AI could not be reached"}`;
    }
    if (stopped()) return null;
    if (typeof sent === "string") return { ended: sent, skipped, reason };
    const { reply, missed } = sent;
    if (reply.problem) reason = reply.problem_reason;

    if (reply.problem === "busy") {
      busyTries += 1;
      if (busyTries > 5) return { ended: `Paused at ${here()}: ${reason}`, skipped, reason };
      for (let left = Math.ceil(reply.retry_after ?? 10 * busyTries); left > 0; left--) {
        onNote(`The AI is busy. Continuing with ${here()} in ${left}s...`);
        await sleep(1000);
        if (stopped()) return null;
      }
      continue;
    }
    if (reply.problem === "fatal") return { ended: `Stopped at ${here()}: ${reason}`, skipped, reason };
    queue.shift();
    busyTries = 0;
    if (reply.problem === "blocked" && part.ids.length > smallest) {
      const half = Math.ceil(part.ids.length / 2);
      queue.unshift({ ids: part.ids.slice(0, half), whole: false }, { ids: part.ids.slice(half), whole: false });
      continue;
    }
    handled += part.ids.length;
    skipped += reply.problem === "blocked" ? part.ids.length : missed;
    await sleep(0); // let the result land before it is sent back with the next section
  }
  return { ended: "", skipped, reason };
}
