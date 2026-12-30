import React from 'react';
import { Menu } from 'lucide-react';
import { useAppConfig } from '../contexts/AppConfigContext';
import '../styles/AppHeader.css';

/**
 * Shared floating header used on every page so the app feels like one surface.
 *
 * Props:
 *   currentPage: 'home' | 'chat' | 'journey'
 *   onNavigateToHome, onNavigateToChat, onNavigateToJourney
 *   onMobileMenu?: () => void  — when present, shows the mobile menu button
 *   children?: ReactNode        — extra controls slotted in header-right
 */
const AppHeader = ({
  currentPage = 'home',
  onNavigateToHome,
  onNavigateToChat,
  onNavigateToJourney,
  onMobileMenu,
  children,
}) => {
  const { config } = useAppConfig();

  const isOnHome = currentPage === 'home';
  const isOnChat = currentPage === 'chat';
  const isOnJourney = currentPage === 'journey';

  return (
    <header className="floating-header app-header">
      <div className="header-left">
        {onMobileMenu && (
          <button className="mobile-menu-button" onClick={onMobileMenu}>
            <Menu size={20} />
          </button>
        )}
        <button
          className="modern-home-btn"
          onClick={onNavigateToHome}
          title={config?.app?.title || 'Cybersecurity Advisor'}
          disabled={isOnHome}
          aria-disabled={isOnHome}
          aria-label={config?.app?.title || 'Cybersecurity Advisor'}
        >
          <img
            src="/brand/cybersecurity-advisor-mark.png"
            alt=""
            className="header-brand-mark"
          />
        </button>
        <div className="header-brand">
          <div className="brand-text">
            <h1>{config?.app?.title || 'Advisory'}</h1>
            <p>{config?.app?.subtitle || 'AI-Powered Guidance'}</p>
          </div>
        </div>
      </div>

      {/* Hide the view pill bar on the home page — home is a landing page,
          not part of the chat ↔ journey surface. */}
      {!isOnHome && (
        <div className="canvas-tabs chat-view-tabs">
          <button className={`tab ${isOnChat ? 'active' : ''}`} onClick={onNavigateToChat}>Chat</button>
          <button className={`tab ${isOnJourney ? 'active' : ''}`} onClick={onNavigateToJourney}>Journey</button>
        </div>
      )}

      {/* Compact mobile dropdown — appears in place of the pill bar at narrow widths */}
      {!isOnHome && (
        <select
          className="canvas-tabs-mobile"
          value={isOnJourney ? 'journey' : 'chat'}
          onChange={(e) => {
            if (e.target.value === 'journey') onNavigateToJourney?.();
            else onNavigateToChat?.();
          }}
        >
          <option value="chat">Chat</option>
          <option value="journey">Journey</option>
        </select>
      )}

      <div className="header-right">
        {children}
      </div>
    </header>
  );
};

export default AppHeader;
