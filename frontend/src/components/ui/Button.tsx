import { Slot } from "radix-ui";
import type { ButtonHTMLAttributes } from "react";
import { cx } from "@/lib/cx";

type Variant = "primary" | "secondary" | "ghost";
type Size = "sm" | "md" | "touch";

const VARIANT: Record<Variant, string> = {
  primary: "bg-accent text-on-accent shadow-[inset_0_1px_0_rgb(255_255_255/0.14),0_1px_2px_rgb(20_24_36/0.12)] hover:bg-accent-hover disabled:bg-sunken disabled:text-ink-3 disabled:shadow-none",
  secondary: "bg-panel text-ink border border-line-2 hover:bg-panel-2 hover:border-ink-3/40",
  ghost: "text-ink-2 hover:bg-sunken hover:text-ink",
};
const SIZE: Record<Size, string> = {
  sm: "h-7 px-2.5 text-xs gap-1.5 rounded-md",
  md: "h-9 px-3.5 text-sm gap-2 rounded-md",
  // スマホでは指で押しやすい高さ（44px）、広い画面ではいつもの高さ
  touch: "h-[44px] px-4 text-base gap-2 rounded-lg sm:h-9 sm:px-3.5 sm:text-sm sm:rounded-md",
};

export function Button({
  variant = "secondary",
  size = "md",
  asChild,
  className,
  ...rest
}: ButtonHTMLAttributes<HTMLButtonElement> & { variant?: Variant; size?: Size; asChild?: boolean }) {
  const Comp = asChild ? Slot.Root : "button";
  return (
    <Comp
      data-variant={variant}
      className={cx(
        "press inline-flex shrink-0 items-center justify-center font-medium whitespace-nowrap transition-[background-color,border-color,color] duration-150",
        "disabled:pointer-events-none disabled:opacity-60 [&[data-variant=primary]]:disabled:opacity-100",
        VARIANT[variant],
        SIZE[size],
        className,
      )}
      {...rest}
    />
  );
}
