"use client";

export function ConfirmButton({
  children,
  confirmText,
  className,
  formAction,
  name,
  value,
}: {
  children: React.ReactNode;
  confirmText?: string;
  className?: string;
  formAction?: (formData: FormData) => void | Promise<void>;
  name?: string;
  value?: string;
}) {
  return (
    <button
      type="submit"
      name={name}
      value={value}
      formAction={formAction}
      className={className}
      onClick={(e) => {
        if (confirmText && !window.confirm(confirmText)) e.preventDefault();
      }}
    >
      {children}
    </button>
  );
}
