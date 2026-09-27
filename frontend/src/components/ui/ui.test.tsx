import { render, screen } from "@testing-library/react";
import { Meter } from "./Meter";
import { Segmented } from "./Segmented";
import { VerdictGlyph } from "./Verdict";

describe("VerdictGlyph", () => {
  it("draws a different shape for each verdict so colour is never the only cue", () => {
    const shape = (v: "pass" | "warn" | "fail" | "missing") => {
      const { container } = render(<VerdictGlyph verdict={v} />);
      return container.querySelector("svg")!.firstElementChild!.tagName;
    };
    expect(new Set([shape("pass"), shape("warn"), shape("fail")]).size).toBe(3);
    const { container } = render(<VerdictGlyph verdict="missing" />);
    expect(container.querySelector("circle")!.getAttribute("stroke-dasharray")).toBeTruthy();
  });

  it("is labelled when given a title", () => {
    render(<VerdictGlyph verdict="fail" title="不適合" />);
    expect(screen.getByRole("img", { name: "不適合" })).toBeInTheDocument();
  });
});

describe("Segmented", () => {
  it("exposes a radiogroup with the current value checked", () => {
    render(
      <Segmented
        label="並べる金額"
        value="total"
        onChange={() => {}}
        options={[
          { value: "total", label: "総調達コスト" },
          { value: "headline", label: "見積金額" },
        ]}
      />,
    );
    expect(screen.getByRole("radio", { name: "総調達コスト" })).toHaveAttribute("aria-checked", "true");
    expect(screen.getByRole("radio", { name: "見積金額" })).toHaveAttribute("tabindex", "-1");
  });
});

describe("Meter", () => {
  it("exposes its value and clamps the bar", () => {
    render(<Meter value={82} max={100} threshold={85} label="納期遵守率" />);
    const meter = screen.getByRole("meter", { name: "納期遵守率" });
    expect(meter).toHaveAttribute("aria-valuenow", "82");
    expect((meter.firstChild as HTMLElement).style.width).toBe("82%");
  });
});
