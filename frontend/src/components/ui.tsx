import { AlertCircle, Check, Copy, LoaderCircle, X } from 'lucide-react';
import {
  useEffect,
  useId,
  useRef,
  useState,
  type ButtonHTMLAttributes,
  type ReactNode,
} from 'react';
import { Link } from 'react-router';

const LOOKS = {
  primary: 'bg-accent text-page font-semibold hover:bg-amber-300',
  plain: 'border border-field bg-raised text-ink hover:bg-line',
  quiet: 'text-soft hover:bg-raised hover:text-ink',
  danger: 'border border-bad text-bad hover:bg-bad hover:text-page',
};
const BUTTON =
  'inline-flex items-center justify-center gap-2 rounded-md px-3.5 py-2 text-sm transition-colors disabled:cursor-not-allowed disabled:opacity-50';
type Look = keyof typeof LOOKS;

export function Button({
  look = 'plain',
  busy = false,
  className = '',
  children,
  disabled,
  ...rest
}: ButtonHTMLAttributes<HTMLButtonElement> & { look?: Look; busy?: boolean }) {
  return (
    <button
      type="button"
      className={`${BUTTON} ${LOOKS[look]} ${className}`}
      disabled={disabled || busy}
      {...rest}
    >
      {busy && <LoaderCircle size={16} className="animate-spin" aria-hidden />}
      {children}
    </button>
  );
}

/** A button that shows only a picture. */
export function Icon({
  label,
  on,
  children,
  ...rest
}: {
  label: string;
  on?: boolean;
  disabled?: boolean;
  onClick: () => void;
  children: ReactNode;
}) {
  return (
    <button
      type="button"
      aria-label={label}
      title={label}
      aria-pressed={on}
      className={`rounded-md p-2 disabled:opacity-40 ${on ? 'bg-accent text-page' : 'text-soft hover:bg-raised hover:text-ink'}`}
      {...rest}
    >
      {children}
    </button>
  );
}

export function LinkButton({
  to,
  look = 'plain',
  children,
}: {
  to: string;
  look?: Look;
  children: ReactNode;
}) {
  return (
    <Link to={to} className={`${BUTTON} ${LOOKS[look]}`}>
      {children}
    </Link>
  );
}

export function DownloadLink({ href, children }: { href: string; children: ReactNode }) {
  return (
    <a href={href} download className={`${BUTTON} ${LOOKS.plain}`}>
      {children}
    </a>
  );
}

/** A labelled form control. The child receives the id it needs. */
export function Field({
  label,
  help,
  children,
}: {
  label: string;
  help?: ReactNode;
  children: (props: { id: string; 'aria-describedby'?: string }) => ReactNode;
}) {
  const id = useId();
  return (
    <div className="space-y-1.5">
      <label htmlFor={id} className="block text-sm font-medium">
        {label}
      </label>
      {children({ id, 'aria-describedby': help ? `${id}-help` : undefined })}
      {help && (
        <p id={`${id}-help`} className="text-sm text-soft">
          {help}
        </p>
      )}
    </div>
  );
}

/** A choice of a few options, each with an explanation. */
export function Choices<T extends string>({
  label,
  value,
  options,
  onChange,
}: {
  label: string;
  value: T;
  options: { value: T; name: string; help: string }[];
  onChange: (value: T) => void;
}) {
  const name = useId();
  return (
    <fieldset>
      <legend className="mb-1.5 text-sm font-medium">{label}</legend>
      <div className="grid gap-2 sm:grid-cols-3">
        {options.map((o) => (
          <label
            key={o.value}
            className={`block cursor-pointer rounded-md border p-3 has-focus-visible:outline-2 has-focus-visible:outline-accent ${
              value === o.value ? 'border-accent bg-raised' : 'border-line hover:border-field'
            }`}
          >
            <input
              type="radio"
              name={name}
              className="sr-only"
              checked={value === o.value}
              onChange={() => onChange(o.value)}
            />
            <span className="block font-medium">{o.name}</span>
            <span className="mt-1 block text-sm text-soft">{o.help}</span>
          </label>
        ))}
      </div>
    </fieldset>
  );
}

export function Dialog({
  title,
  onClose,
  children,
}: {
  title: string;
  onClose: () => void;
  children: ReactNode;
}) {
  const ref = useRef<HTMLDialogElement>(null);
  const titleId = useId();
  useEffect(() => {
    const dialog = ref.current;
    dialog?.showModal();
    return () => dialog?.close();
  }, []);
  return (
    <dialog
      ref={ref}
      aria-labelledby={titleId}
      onCancel={(e) => {
        e.preventDefault();
        onClose();
      }}
      className="m-auto w-full max-w-xl rounded-lg border border-line bg-panel p-6 text-ink shadow-2xl"
    >
      <div className="mb-5 flex items-start justify-between gap-4">
        <h2 id={titleId}>{title}</h2>
        <button
          type="button"
          onClick={onClose}
          aria-label="Close"
          className="text-soft hover:text-ink"
        >
          <X size={20} aria-hidden />
        </button>
      </div>
      {children}
    </dialog>
  );
}

/** Asks before something that cannot be undone. */
export function Confirm({
  title,
  action,
  busy,
  error,
  onConfirm,
  onClose,
  children,
}: {
  title: string;
  action: string;
  busy: boolean;
  error?: Error | null;
  onConfirm: () => void;
  onClose: () => void;
  children: ReactNode;
}) {
  return (
    <Dialog title={title} onClose={onClose}>
      <div className="space-y-5">
        <div className="text-soft">{children}</div>
        <Problem error={error} />
        <div className="flex justify-end gap-2">
          <Button onClick={onClose}>Cancel</Button>
          <Button look="danger" busy={busy} onClick={onConfirm}>
            {action}
          </Button>
        </div>
      </div>
    </Dialog>
  );
}

export function Problem({ error, retry }: { error?: Error | null; retry?: () => void }) {
  if (!error) return null;
  return (
    <div
      role="alert"
      className="flex items-center gap-3 rounded-md border border-bad/60 bg-bad/10 px-4 py-3 text-sm"
    >
      <AlertCircle size={18} className="shrink-0 text-bad" aria-hidden />
      <span className="grow">{error.message}</span>
      {retry && <Button onClick={retry}>Try again</Button>}
    </div>
  );
}

export function Loading() {
  return (
    <div role="status" className="flex items-center justify-center gap-3 p-12 text-soft">
      <LoaderCircle size={20} className="animate-spin" aria-hidden />
      Loading
    </div>
  );
}

/** Shows loading and errors for a query, then its data. */
export function Loaded<T>({
  query,
  children,
}: {
  query: { data: T | undefined; error: Error | null; refetch: () => unknown };
  children: (data: T) => ReactNode;
}) {
  if (query.data !== undefined) return <>{children(query.data)}</>;
  if (query.error) return <Problem error={query.error} retry={() => void query.refetch()} />;
  return <Loading />;
}

export function Empty({ title, children }: { title: string; children?: ReactNode }) {
  return (
    <div className="rounded-lg border border-dashed border-line px-6 py-14 text-center">
      <p className="text-lg font-medium">{title}</p>
      {children && <div className="mx-auto mt-2 max-w-md space-y-5 text-soft">{children}</div>}
    </div>
  );
}

const TONES = {
  good: 'border-good/60 text-good',
  warn: 'border-warn/60 text-warn',
  bad: 'border-bad/60 text-bad',
  plain: 'border-line text-soft',
};

export function Badge({
  tone = 'plain',
  children,
}: {
  tone?: keyof typeof TONES;
  children: ReactNode;
}) {
  return (
    <span
      className={`inline-flex items-center gap-1 rounded-full border bg-page/80 px-2 py-0.5 text-xs whitespace-nowrap ${TONES[tone]}`}
    >
      {children}
    </span>
  );
}

export function Progress({ value, label }: { value: number; label: string }) {
  return (
    <div
      role="progressbar"
      aria-label={label}
      aria-valuenow={Math.round(value * 100)}
      aria-valuemin={0}
      aria-valuemax={100}
      className="h-2 overflow-hidden rounded-full bg-raised"
    >
      <div className="h-full rounded-full bg-accent" style={{ width: `${value * 100}%` }} />
    </div>
  );
}

/** Text to copy, such as a command or a one-time link. */
export function CopyBox({ text, label }: { text: string; label: string }) {
  const [copied, setCopied] = useState(false);
  const box = useRef<HTMLTextAreaElement>(null);
  const copy = async () => {
    try {
      await navigator.clipboard.writeText(text);
      setCopied(true);
      setTimeout(() => setCopied(false), 2000);
    } catch {
      box.current?.select(); // the browser refused: let the person copy by hand
    }
  };
  return (
    <div className="space-y-2">
      <textarea
        ref={box}
        readOnly
        aria-label={label}
        value={text}
        rows={Math.min(6, Math.ceil(text.length / 60))}
        className="input resize-none font-mono text-sm break-all"
      />
      <Button onClick={() => void copy()}>
        {copied ? <Check size={16} aria-hidden /> : <Copy size={16} aria-hidden />}
        {copied ? 'Copied' : 'Copy'}
      </Button>
    </div>
  );
}
