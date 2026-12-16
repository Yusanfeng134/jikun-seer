"use client";

export function SelectAllCheckbox({ formId }: { formId: string }) {
  return (
    <input
      type="checkbox"
      aria-label="全选"
      onChange={(e) => {
        const on = e.currentTarget.checked;
        document
          .querySelectorAll<HTMLInputElement>(
            `input[type="checkbox"][form="${formId}"][name="uid"]`
          )
          .forEach((x) => {
            x.checked = on;
          });
      }}
    />
  );
}
