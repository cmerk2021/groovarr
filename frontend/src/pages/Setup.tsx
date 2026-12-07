import { useMutation, useQuery, useQueryClient } from "@tanstack/react-query";
import { ArrowLeft, ArrowRight, Check, CheckCircle2, CircleDashed, XCircle } from "lucide-react";
import { useState, type FormEvent } from "react";
import { useNavigate } from "react-router-dom";
import { api, type AuthStatus, type ServiceName } from "../api";
import { ConnectionsForm, LibraryBasics, useDraft } from "../components/SettingsForms";
import { useToast } from "../components/toast";
import { ErrorBox, Field, PageLoader, Spinner } from "../components/ui";

const STEPS = ["Admin account", "Connections", "Library"];

export function SetupPage({ auth }: { auth: AuthStatus }) {
  const [step, setStep] = useState(auth.needs_admin ? 0 : 1);
  return (
    <div className="min-h-full flex flex-col items-center px-4 py-10">
      <div className="flex items-center gap-2 mb-2">
        <img src="/favicon.svg" alt="" className="h-9 w-9" />
        <span className="text-2xl font-bold text-slate-100">
          Groov<span className="text-accent">arr</span> setup
        </span>
      </div>
      <p className="text-sm text-slate-400 mb-6 text-center max-w-xl">
        Connect Groovarr to Navidrome, slskd and Spotify, then choose how your library is organized. You can re-run
        this wizard any time from Settings.
      </p>
      <ol className="flex items-center gap-2 mb-8 text-sm">
        {STEPS.map((s, i) => (
          <li key={s} className="flex items-center gap-2">
            <span
              className={`flex h-7 w-7 items-center justify-center rounded-full text-xs font-bold ${
                i < step ? "bg-accent text-base-950" : i === step ? "bg-accent-muted text-accent ring-2 ring-accent" : "bg-base-700 text-slate-400"
              }`}
            >
              {i < step ? <Check className="h-4 w-4" /> : i + 1}
            </span>
            <span className={i === step ? "text-slate-100" : "text-slate-500"}>{s}</span>
            {i < STEPS.length - 1 && <span className="w-8 h-px bg-base-600" />}
          </li>
        ))}
      </ol>
      <div className="w-full max-w-3xl">
        {step === 0 && <AdminStep onDone={() => setStep(1)} />}
        {step === 1 && <ConnectionsStep onNext={() => setStep(2)} />}
        {step === 2 && <LibraryStep onBack={() => setStep(1)} />}
      </div>
    </div>
  );
}

function AdminStep({ onDone }: { onDone: () => void }) {
  const qc = useQueryClient();
  const [username, setUsername] = useState("admin");
  const [password, setPassword] = useState("");
  const [confirm, setConfirm] = useState("");
  const [error, setError] = useState<string | null>(null);
  const create = useMutation({
    mutationFn: () => api.setupAdmin(username, password),
    onSuccess: async () => {
      await qc.invalidateQueries({ queryKey: ["auth"] });
      onDone();
    },
    onError: (e) => setError(e instanceof Error ? e.message : String(e)),
  });
  const submit = (e: FormEvent) => {
    e.preventDefault();
    setError(null);
    if (password.length < 8) return setError("Password must be at least 8 characters.");
    if (password !== confirm) return setError("Passwords do not match.");
    create.mutate();
  };
  return (
    <form onSubmit={submit} className="card p-6 max-w-md mx-auto space-y-4">
      <h2 className="text-lg font-semibold text-slate-100">Create the admin account</h2>
      <p className="text-sm text-slate-400">Groovarr has a single user. You'll use this to sign in.</p>
      <Field label="Username">
        <input className="input" value={username} onChange={(e) => setUsername(e.target.value)} autoComplete="username" />
      </Field>
      <Field label="Password" help="At least 8 characters.">
        <input className="input" type="password" value={password} onChange={(e) => setPassword(e.target.value)} autoComplete="new-password" />
      </Field>
      <Field label="Confirm password">
        <input className="input" type="password" value={confirm} onChange={(e) => setConfirm(e.target.value)} autoComplete="new-password" />
      </Field>
      {error && <div className="text-sm text-red-400">{error}</div>}
      <button className="btn-primary w-full" disabled={create.isPending}>
        {create.isPending ? <Spinner /> : null} Create account <ArrowRight className="h-4 w-4" />
      </button>
    </form>
  );
}

function ConnectionsStep({ onNext }: { onNext: () => void }) {
  const toast = useToast();
  const qc = useQueryClient();
  const settings = useQuery({ queryKey: ["settings"], queryFn: api.settings });
  const draft = useDraft(settings.data);
  const [results, setResults] = useState<Partial<Record<ServiceName, boolean>>>({});
  const save = useMutation({
    mutationFn: () => api.saveSettings(draft.changes()),
    onSuccess: (data) => {
      qc.setQueryData(["settings"], data);
      draft.reset();
      onNext();
    },
    onError: (e) => toast.error(e),
  });
  if (settings.isLoading) return <PageLoader />;
  if (settings.error || !settings.data) return <ErrorBox error={settings.error} />;
  const allGreen = (["navidrome", "slskd", "spotify"] as ServiceName[]).every((s) => results[s]);
  return (
    <div className="space-y-4">
      <ConnectionsForm
        payload={settings.data}
        draft={draft}
        onResult={(s, ok) => setResults((r) => ({ ...r, [s]: ok }))}
      />
      <div className="card p-4 flex flex-wrap items-center gap-4">
        {(["navidrome", "slskd", "spotify"] as ServiceName[]).map((s) => (
          <span key={s} className="flex items-center gap-1.5 text-sm text-slate-300">
            {results[s] === true ? (
              <CheckCircle2 className="h-4 w-4 text-emerald-400" />
            ) : results[s] === false ? (
              <XCircle className="h-4 w-4 text-red-400" />
            ) : (
              <CircleDashed className="h-4 w-4 text-slate-500" />
            )}
            {s === "navidrome" ? "Navidrome" : s === "slskd" ? "slskd" : "Spotify"}
          </span>
        ))}
        <div className="flex-1" />
        {!allGreen && <span className="text-xs text-slate-500">Test each connection, or continue and fix later.</span>}
        <button className="btn-primary" onClick={() => save.mutate()} disabled={save.isPending}>
          {save.isPending && <Spinner />} {allGreen ? "Next" : "Save and continue"} <ArrowRight className="h-4 w-4" />
        </button>
      </div>
    </div>
  );
}

function LibraryStep({ onBack }: { onBack: () => void }) {
  const toast = useToast();
  const qc = useQueryClient();
  const navigate = useNavigate();
  const settings = useQuery({ queryKey: ["settings"], queryFn: api.settings });
  const draft = useDraft(settings.data);
  const finish = useMutation({
    mutationFn: async () => {
      const changes = draft.changes();
      if (Object.keys(changes).length) await api.saveSettings(changes);
      return api.completeSetup();
    },
    onSuccess: async (data) => {
      qc.setQueryData(["settings"], data);
      await qc.invalidateQueries({ queryKey: ["auth"] });
      toast.success("Setup complete. Search for some music!");
      navigate("/");
    },
    onError: (e) => toast.error(e),
  });
  if (settings.isLoading) return <PageLoader />;
  if (settings.error || !settings.data) return <ErrorBox error={settings.error} />;
  return (
    <div className="space-y-4">
      <div className="card p-5">
        <h2 className="text-lg font-semibold text-slate-100 mb-4">Library</h2>
        <LibraryBasics payload={settings.data} draft={draft} />
      </div>
      <div className="flex justify-between">
        <button className="btn-secondary" onClick={onBack}>
          <ArrowLeft className="h-4 w-4" /> Back
        </button>
        <button className="btn-primary" onClick={() => finish.mutate()} disabled={finish.isPending}>
          {finish.isPending && <Spinner />} Finish setup <Check className="h-4 w-4" />
        </button>
      </div>
    </div>
  );
}

export function LoginPage() {
  const qc = useQueryClient();
  const [username, setUsername] = useState("");
  const [password, setPassword] = useState("");
  const [error, setError] = useState<string | null>(null);
  const login = useMutation({
    mutationFn: () => api.login(username, password),
    onSuccess: () => qc.invalidateQueries({ queryKey: ["auth"] }),
    onError: (e) => setError(e instanceof Error ? e.message : String(e)),
  });
  return (
    <div className="min-h-full flex items-center justify-center px-4">
      <form
        className="card p-6 w-full max-w-sm space-y-4"
        onSubmit={(e) => {
          e.preventDefault();
          setError(null);
          login.mutate();
        }}
      >
        <div className="flex items-center gap-2 justify-center mb-2">
          <img src="/favicon.svg" alt="" className="h-9 w-9" />
          <span className="text-2xl font-bold text-slate-100">
            Groov<span className="text-accent">arr</span>
          </span>
        </div>
        <Field label="Username">
          <input className="input" value={username} onChange={(e) => setUsername(e.target.value)} autoComplete="username" autoFocus />
        </Field>
        <Field label="Password">
          <input className="input" type="password" value={password} onChange={(e) => setPassword(e.target.value)} autoComplete="current-password" />
        </Field>
        {error && <div className="text-sm text-red-400">{error}</div>}
        <button className="btn-primary w-full" disabled={login.isPending || !username || !password}>
          {login.isPending && <Spinner />} Sign in
        </button>
      </form>
    </div>
  );
}
