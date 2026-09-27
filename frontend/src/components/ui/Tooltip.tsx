import { Tooltip } from "radix-ui";
import type { ReactNode } from "react";

export const TooltipProvider = ({ children }: { children: ReactNode }) => (
  // 最初の 1 つは少し待ち、続けて別の記号に移ったときはすぐ出す
  <Tooltip.Provider delayDuration={250} skipDelayDuration={400}>
    {children}
  </Tooltip.Provider>
);

export function Tip({ content, children, side = "top" }: { content: ReactNode; children: ReactNode; side?: "top" | "bottom" | "left" | "right" }) {
  return (
    <Tooltip.Root>
      <Tooltip.Trigger asChild>{children}</Tooltip.Trigger>
      <Tooltip.Portal>
        <Tooltip.Content
          side={side}
          sideOffset={6}
          collisionPadding={12}
          className="tip z-50 rounded-md bg-ink px-2.5 py-2 text-xs leading-[18px] text-on-ink shadow-pop"
        >
          {content}
        </Tooltip.Content>
      </Tooltip.Portal>
    </Tooltip.Root>
  );
}
