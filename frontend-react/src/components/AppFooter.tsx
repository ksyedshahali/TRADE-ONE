import React from "react";
import {
  BrandLogoIcon,
  LinkedinIcon,
  MailIcon,
  PhoneIcon,
} from "./Icons";

const CONTACT = {
  email: "ksyedkhan4747@gmail.com",
  phoneDisplay: "+1 (737)-296-9625",
  whatsappUrl: "https://wa.me/17372969625",
  linkedinUrl: "https://www.linkedin.com/in/syed-shah-ali-khan-017695176",
};

interface AppFooterProps {
  variant?: "workspace" | "auth";
  hasAiPill?: boolean;
}

export const AppFooter: React.FC<AppFooterProps> = ({
  variant = "workspace",
  hasAiPill = false,
}) => {
  return (
    <footer
      className={[
        "app-footer",
        variant === "auth" ? "app-footer--auth" : "app-footer--workspace",
        hasAiPill ? "app-footer--with-ai-pill" : "",
      ]
        .filter(Boolean)
        .join(" ")}
    >
      <div className="app-footer-inner">
        <div className="app-footer-brand-col">
          <div className="app-footer-brand-card">
            <span className="app-footer-mark" aria-hidden="true">
              <BrandLogoIcon size={16} />
            </span>
            <div>
              <div className="app-footer-brand-title">Trade One</div>
              <div className="app-footer-brand-sub">Quant Trading &amp; AI Studio</div>
            </div>
          </div>

          <p className="app-footer-desc">
            Algorithmic strategy backtesting, automated Zerodha Kite execution, and AI-powered equity research.
          </p>
        </div>

        <ul className="app-footer-contact-list">
          <li>
            <MailIcon size={14} className="app-footer-contact-icon" />
            <a href={`mailto:${CONTACT.email}`}>{CONTACT.email}</a>
          </li>
          <li>
            <PhoneIcon size={14} className="app-footer-contact-icon" />
            <a href={CONTACT.whatsappUrl} target="_blank" rel="noreferrer">
              {CONTACT.phoneDisplay} (WhatsApp)
            </a>
          </li>
          <li>
            <LinkedinIcon size={14} className="app-footer-contact-icon" />
            <a href={CONTACT.linkedinUrl} target="_blank" rel="noreferrer">
              LinkedIn — Syed Shah Ali Khan
            </a>
          </li>
        </ul>
      </div>
    </footer>
  );
};
