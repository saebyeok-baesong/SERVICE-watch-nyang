import type { LogArea } from "../logs/paths";

export const TEAM_AREAS = ["infrastructure", "security"] as const;
export const AREAS = ["all", ...TEAM_AREAS] as const;
export const areaLabel: Record<LogArea, string> = { all: "전체", infrastructure: "인프라", security: "보안" };

type AreaFilterProps = {
  name: string;
  area: LogArea;
  options?: readonly LogArea[];
  onChange: (area: LogArea) => void;
};

export function AreaFilter({ name, area, options = AREAS, onChange }: AreaFilterProps) {
  return (
    <fieldset className="min-w-0">
      <legend className="mb-1 text-xs text-(--wn-muted)">조회 영역</legend>
      <div className="wn-card-surface inline-flex flex-wrap gap-1 border border-(--wn-line) bg-(--wn-cream)/60 p-1">
        {options.map((option) => (
          <label key={option} className="relative cursor-pointer">
            <input className="peer sr-only" type="radio" name={name} value={option}
              checked={area === option} onChange={() => onChange(option)} />
            <span className="wn-card-surface block px-3 py-1.5 text-center text-sm font-medium text-(--wn-ink) peer-checked:bg-(--wn-navy) peer-checked:font-semibold peer-checked:text-white peer-focus-visible:outline-2 peer-focus-visible:outline-offset-2 peer-focus-visible:outline-(--wn-peri)">
              {areaLabel[option]}
            </span>
          </label>
        ))}
      </div>
    </fieldset>
  );
}
