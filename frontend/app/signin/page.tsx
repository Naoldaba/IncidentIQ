"use client";

// Sign in / register screen. Split layout: branding panel on the left,
// auth form on the right. On success the user is redirected to the dashboard.

import { useRouter } from "next/navigation";
import { FormEvent, useEffect, useState } from "react";

import { ApiError } from "../../lib/api";
import { useAuth } from "../../lib/auth";
import { EyeIcon, EyeOffIcon, LockIcon, SearchIcon } from "../../components/icons";

type Mode = "signin" | "register";

function PipelineIcon({ d, size = 20 }: { d: string; size?: number }) {
  return (
    <svg
      width={size}
      height={size}
      viewBox="0 0 24 24"
      fill="none"
      stroke="currentColor"
      strokeWidth={1.8}
      strokeLinecap="round"
      strokeLinejoin="round"
    >
      <path d={d} />
    </svg>
  );
}

function MailIcon({ size = 16 }: { size?: number }) {
  return (
    <svg
      width={size}
      height={size}
      viewBox="0 0 24 24"
      fill="none"
      stroke="currentColor"
      strokeWidth={1.8}
      strokeLinecap="round"
      strokeLinejoin="round"
    >
      <rect x="2" y="4" width="20" height="16" rx="2" />
      <path d="m2 7 10 6 10-6" />
    </svg>
  );
}

function ArrowRightIcon({ size = 16 }: { size?: number }) {
  return (
    <svg
      width={size}
      height={size}
      viewBox="0 0 24 24"
      fill="none"
      stroke="currentColor"
      strokeWidth={2}
      strokeLinecap="round"
      strokeLinejoin="round"
    >
      <path d="M5 12h14M13 6l6 6-6 6" />
    </svg>
  );
}

function ArrowLeftIcon({ size = 16 }: { size?: number }) {
  return (
    <svg
      width={size}
      height={size}
      viewBox="0 0 24 24"
      fill="none"
      stroke="currentColor"
      strokeWidth={2}
      strokeLinecap="round"
      strokeLinejoin="round"
    >
      <path d="M19 12H5M11 6l-6 6 6 6" />
    </svg>
  );
}

function CheckIcon({ size = 14 }: { size?: number }) {
  return (
    <svg
      width={size}
      height={size}
      viewBox="0 0 24 24"
      fill="none"
      stroke="currentColor"
      strokeWidth={2.4}
      strokeLinecap="round"
      strokeLinejoin="round"
    >
      <path d="M20 6 9 17l-5-5" />
    </svg>
  );
}

// Agent pipeline steps shown on the branding panel.
const PIPELINE_STEPS = [
  {
    num: "01",
    title: "Correlate",
    sub: "Signal ingestion",
    icon: "M12 3v18M3 12h18M5.6 5.6l12.8 12.8M18.4 5.6 5.6 18.4",
  },
  {
    num: "02",
    title: "Investigate",
    sub: "Evidence trace",
    icon: "M11 4a7 7 0 1 0 0 14 7 7 0 0 0 0-14ZM20 20l-3.5-3.5",
  },
  {
    num: "03",
    title: "Resolve",
    sub: "Coordinated fix",
    icon: "M9 12l2 2 4-4M12 2a10 10 0 1 0 0 20 10 10 0 0 0 0-20Z",
  },
];

function EmailInput({
  value,
  onChange,
}: {
  value: string;
  onChange: (v: string) => void;
}) {
  return (
    <div className="auth-field-input">
      <span className="lead-icon">
        <MailIcon />
      </span>
      <input
        type="email"
        value={value}
        onChange={(e) => onChange(e.target.value)}
        required
        autoComplete="email"
        placeholder="you@company.com"
      />
    </div>
  );
}

function PasswordInput({
  value,
  onChange,
  show,
  onToggle,
  placeholder,
  autoComplete,
  minLength,
}: {
  value: string;
  onChange: (v: string) => void;
  show: boolean;
  onToggle: () => void;
  placeholder: string;
  autoComplete: string;
  minLength?: number;
}) {
  return (
    <div className="auth-field-input">
      <span className="lead-icon">
        <LockIcon size={16} />
      </span>
      <input
        type={show ? "text" : "password"}
        value={value}
        onChange={(e) => onChange(e.target.value)}
        required
        minLength={minLength}
        autoComplete={autoComplete}
        placeholder={placeholder}
        style={{ width: "100%", paddingRight: 40 }}
      />
      <button
        type="button"
        onClick={onToggle}
        aria-label={show ? "Hide password" : "Show password"}
        className="auth-eye"
      >
        {show ? <EyeOffIcon size={16} /> : <EyeIcon size={16} />}
      </button>
    </div>
  );
}

export default function SignInPage() {
  const { user, loading, signIn, signUp } = useAuth();
  const router = useRouter();

  const [mode, setMode] = useState<Mode>("signin");
  const [step, setStep] = useState<1 | 2>(1);
  const [email, setEmail] = useState("");
  const [password, setPassword] = useState("");
  const [confirmPassword, setConfirmPassword] = useState("");
  const [firstName, setFirstName] = useState("");
  const [lastName, setLastName] = useState("");
  const [workspaceName, setWorkspaceName] = useState("");
  const [jobTitle, setJobTitle] = useState("");
  const [customJobTitle, setCustomJobTitle] = useState("");
  const [error, setError] = useState<string | null>(null);
  const [submitting, setSubmitting] = useState(false);
  const [showPassword, setShowPassword] = useState(false);
  const [showConfirm, setShowConfirm] = useState(false);

  useEffect(() => {
    if (!loading && user) router.replace("/");
  }, [loading, user, router]);

  // Switch between sign-in and the (two-step) registration flow.
  function switchMode(next: Mode) {
    setMode(next);
    setStep(1);
    setError(null);
  }

  // Validate the "Account" step before advancing to the "Business" step.
  // Backend stores a single name field; combine the two inputs.
  const fullName = [firstName.trim(), lastName.trim()].filter(Boolean).join(" ");

  function handleContinue() {
    setError(null);
    if (!firstName.trim()) return setError("Please enter your first name.");
    if (!lastName.trim()) return setError("Please enter your last name.");
    if (!email.trim()) return setError("Please enter your work email.");
    if (password.length < 8)
      return setError("Password must be at least 8 characters.");
    if (password !== confirmPassword)
      return setError("Passwords do not match.");
    setStep(2);
  }

  async function onSubmit(e: FormEvent) {
    e.preventDefault();
    setError(null);

    if (mode === "register") {
      // Guard again at submit time in case the account step was bypassed.
      if (password !== confirmPassword) {
        setStep(1);
        return setError("Passwords do not match.");
      }
    }

    setSubmitting(true);
    try {
      if (mode === "signin") {
        await signIn(email.trim(), password);
      } else {
        const finalTitle = jobTitle === "Other" ? customJobTitle.trim() : jobTitle;
        await signUp(email.trim(), password, fullName, workspaceName.trim(), finalTitle || undefined);
      }
      router.replace("/");
    } catch (err) {
      setError(err instanceof ApiError ? err.message : "Something went wrong.");
    } finally {
      setSubmitting(false);
    }
  }

  return (
    <main className="auth-shell">
      {/* Left branding panel */}
      <div className="auth-left">
        <div className="auth-brand">
          <span className="logo-badge">
            <SearchIcon size={18} />
          </span>
          <div>
            <div className="auth-brand-name">IncidentIQ</div>
            <div className="auth-brand-sub">Ops Intelligence</div>
          </div>
        </div>

        <div className="auth-hero">
          <h2>
            Autonomous
            <br />
            Incident Intelligence
            <br />
            Platform
          </h2>
          <p>
            A <span className="hl">multi-agent platform</span> for incident
            correlation, <span className="hl">evidence-based</span> investigation,
            change impact analysis, and <span className="hl">coordinated</span>{" "}
            response.
          </p>

          <div className="auth-pipeline">
            <div className="auth-pipeline-head">
              <span className="auth-pipeline-label">
                <PipelineIcon
                  size={14}
                  d="M4 7h4l2 10 2-14 2 8h4"
                />
                Agent Pipeline
              </span>
              <span className="pill ok auth-pipeline-active">Active</span>
            </div>
            <div className="auth-pipeline-steps">
              {PIPELINE_STEPS.map((step) => (
                <div className="auth-pipeline-step" key={step.num}>
                  <div className="auth-step-top">
                    <span className="auth-step-badge">
                      <PipelineIcon size={16} d={step.icon} />
                    </span>
                    <span className="auth-step-num">{step.num}</span>
                  </div>
                  <div className="auth-step-title">{step.title}</div>
                  <div className="auth-step-sub">{step.sub}</div>
                </div>
              ))}
            </div>
          </div>
        </div>

        <div className="auth-foot">
          <span className="auth-version">v2.0 · Enterprise</span>
        </div>
      </div>

      {/* Right auth form */}
      <div className="auth-right">
        <div className="auth-card">
          <h1>
            {mode === "signin"
              ? "Sign in to IncidentIQ"
              : "Create your workspace"}
          </h1>
          <div className="tag">
            {mode === "signin"
              ? "Access your organization's incident command workspace"
              : step === 1
                ? "Start with your account details"
                : "Now tell us about your team"}
          </div>

          {mode === "register" && (
            <div className="auth-steps" aria-hidden>
              <div className={`auth-stepper ${step >= 1 ? "active" : ""}`}>
                <span className="auth-stepper-num">
                  {step > 1 ? <CheckIcon size={14} /> : "1"}
                </span>
                <span className="auth-stepper-label">Account</span>
              </div>
              <span className="auth-stepper-line" />
              <div className={`auth-stepper ${step >= 2 ? "active" : ""}`}>
                <span className="auth-stepper-num">2</span>
                <span className="auth-stepper-label">Business</span>
              </div>
            </div>
          )}

          <form onSubmit={onSubmit} className="form" style={{ marginTop: 0 }}>
            {/* ---------------- Sign in ---------------- */}
            {mode === "signin" && (
              <>
                <label className="field">
                  <span>Work email</span>
                  <EmailInput value={email} onChange={setEmail} />
                </label>
                <label className="field">
                  <div className="field-row">
                    <span>Password</span>
                    <a href="/forgot-password" className="auth-forgot">
                      Forgot password?
                    </a>
                  </div>
                  <PasswordInput
                    value={password}
                    onChange={setPassword}
                    show={showPassword}
                    onToggle={() => setShowPassword(!showPassword)}
                    placeholder="Enter your password"
                    autoComplete="current-password"
                  />
                </label>
              </>
            )}

            {/* ------- Register · Step 1: Account ------- */}
            {mode === "register" && step === 1 && (
              <>
                <div className="field-pair">
                  <label className="field">
                    <span>First name</span>
                    <input
                      value={firstName}
                      onChange={(e) => setFirstName(e.target.value)}
                      required
                      autoComplete="given-name"
                      placeholder="Elena"
                    />
                  </label>
                  <label className="field">
                    <span>Last name</span>
                    <input
                      value={lastName}
                      onChange={(e) => setLastName(e.target.value)}
                      required
                      autoComplete="family-name"
                      placeholder="Rostova"
                    />
                  </label>
                </div>
                <label className="field">
                  <span>Work email</span>
                  <EmailInput value={email} onChange={setEmail} />
                </label>
                <label className="field">
                  <span>Password</span>
                  <PasswordInput
                    value={password}
                    onChange={setPassword}
                    show={showPassword}
                    onToggle={() => setShowPassword(!showPassword)}
                    placeholder="Create a password"
                    autoComplete="new-password"
                    minLength={8}
                  />
                  <span className="hint">At least 8 characters.</span>
                </label>
                <label className="field">
                  <span>Confirm password</span>
                  <PasswordInput
                    value={confirmPassword}
                    onChange={setConfirmPassword}
                    show={showConfirm}
                    onToggle={() => setShowConfirm(!showConfirm)}
                    placeholder="Re-enter your password"
                    autoComplete="new-password"
                    minLength={8}
                  />
                </label>
              </>
            )}

            {/* ------- Register · Step 2: Business ------ */}
            {mode === "register" && step === 2 && (
              <>
                <label className="field">
                  <span>Workspace name</span>
                  <input
                    value={workspaceName}
                    onChange={(e) => setWorkspaceName(e.target.value)}
                    required
                    placeholder="Acme SRE"
                  />
                </label>
                <label className="field">
                  <span>Your role</span>
                  <select
                    value={jobTitle}
                    onChange={(e) => {
                      setJobTitle(e.target.value);
                      if (e.target.value !== "Other") setCustomJobTitle("");
                    }}
                    style={{ width: "100%" }}
                  >
                    <option value="">Select your role</option>
                    <option value="Site Reliability Engineer">Site Reliability Engineer</option>
                    <option value="Software Engineer">Software Engineer</option>
                    <option value="DevOps Engineer">DevOps Engineer</option>
                    <option value="Engineering Manager">Engineering Manager</option>
                    <option value="Platform Engineer">Platform Engineer</option>
                    <option value="Security Engineer">Security Engineer</option>
                    <option value="Other">Other</option>
                  </select>
                </label>
                {jobTitle === "Other" && (
                  <label className="field">
                    <span>Specify your role</span>
                    <input
                      value={customJobTitle}
                      onChange={(e) => setCustomJobTitle(e.target.value)}
                      placeholder="e.g. Data Engineer"
                      maxLength={100}
                    />
                  </label>
                )}
              </>
            )}

            {error && <div className="alert">{error}</div>}

            {/* ---------------- Actions ---------------- */}
            {mode === "signin" && (
              <>
                <button
                  className="btn primary auth-submit"
                  type="submit"
                  disabled={submitting}
                >
                  {submitting ? "Please wait…" : "Sign In to Workspace"}
                  {!submitting && <ArrowRightIcon size={16} />}
                </button>
                <button
                  type="button"
                  className="btn auth-secondary"
                  onClick={() => switchMode("register")}
                >
                  Create an Account
                </button>
              </>
            )}

            {mode === "register" && step === 1 && (
              <>
                <button
                  type="button"
                  className="btn primary auth-submit"
                  onClick={handleContinue}
                >
                  Continue
                  <ArrowRightIcon size={16} />
                </button>
                <button
                  type="button"
                  className="btn auth-secondary"
                  onClick={() => switchMode("signin")}
                >
                  Sign in instead
                </button>
              </>
            )}

            {mode === "register" && step === 2 && (
              <>
                <button
                  className="btn primary auth-submit"
                  type="submit"
                  disabled={submitting}
                >
                  {submitting ? "Please wait…" : "Create Workspace"}
                  {!submitting && <ArrowRightIcon size={16} />}
                </button>
                <button
                  type="button"
                  className="btn auth-secondary"
                  onClick={() => {
                    setStep(1);
                    setError(null);
                  }}
                >
                  <ArrowLeftIcon size={16} />
                  Back
                </button>
              </>
            )}
          </form>
        </div>
      </div>
    </main>
  );
}
