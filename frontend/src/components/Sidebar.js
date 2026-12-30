import React, { useState, useEffect } from 'react';
import {
  MessageSquare,
  SquarePen,
  Search,
  MoreVertical,
  Trash2,
  LogOut,
  User,
  UserCircle,
  DatabaseZap,
  KeyRound,
  PanelLeft,
  ChevronRight,
  Activity,
  Cpu,
  Map,
  Eraser,
  Sun,
  Moon,
  Monitor,
  Check,
  BookOpen,
} from 'lucide-react';
import * as LucideIcons from 'lucide-react';
import { useAppConfig } from '../contexts/AppConfigContext';
import { useTheme } from '../contexts/ThemeContext';
import UserAvatarPicker from './UserAvatarPicker';
import CopyrightNotice from './CopyrightNotice';
import BuildStamp from './BuildStamp';
import ModelAssignmentsModal from './ModelAssignmentsModal';
import '../styles/Sidebar.css';

const APPEARANCE_OPTIONS = [
  { value: 'system', label: 'System', Icon: Monitor },
  { value: 'light', label: 'Light', Icon: Sun },
  { value: 'dark', label: 'Dark', Icon: Moon },
];

const Sidebar = ({
  user,
  currentSessionId,
  onSelectSession,
  onNewChat,
  onSignOut,
  authToken,
  onSidebarToggle,
  isMobileOpen = false,
  onMobileToggle,
  refreshTrigger,
  onCurrentSessionDeleted,
  pageContext = 'chat',
  userAvatarId,
  onAvatarChange,
  onOpenProfile,
  onOpenAccount,
  onOpenClearData,
  onOpenModelStatus,
  onNavigateToJourney,
  onRemoveSampleData,
  statedGoal = '',
}) => {
  const { config } = useAppConfig();
  const { preference, setThemePreference } = useTheme();
  const isOnJourney = pageContext === 'journey';
  const isGuest = Boolean(user?.is_guest);
  const guestStyleLabel = (() => {
    if (!isGuest) return null;
    const stored = (user?.guest_label || '').trim();
    if (stored) return stored.charAt(0).toUpperCase() + stored.slice(1).toLowerCase();
    const persona = (user?.guest_persona || '').toLowerCase();
    if (persona === 'personal') return 'Personal';
    if (persona === 'business') return 'Business';
    if (persona === 'other') return 'Custom';
    return 'Guest';
  })();
  const [showAvatarPicker, setShowAvatarPicker] = useState(false);
  const [showModels, setShowModels] = useState(false);
  const avatarOptions = config?.app?.user_avatars || [];
  const currentAvatar = avatarOptions.find(a => a.id === userAvatarId);
  const AvatarIcon = currentAvatar ? (LucideIcons[currentAvatar.icon] || User) : User;
  const [chatSessions, setChatSessions] = useState([]);
  const [searchTerm, setSearchTerm] = useState('');
  const [isLoading, setIsLoading] = useState(true);
  const [showUserMenu, setShowUserMenu] = useState(false);
  const [showAppearanceMenu, setShowAppearanceMenu] = useState(false);
  const [isCollapsed, setIsCollapsed] = useState(false);
  const [isCreatingNewChat, setIsCreatingNewChat] = useState(false);

  useEffect(() => {
    if (authToken) {
      fetchChatSessions();
    }
  }, [authToken]);

  useEffect(() => {
    const handleOverlayClick = (e) => {
      // Only close if clicking the overlay itself, not the sidebar
      if (e.target.classList.contains('mobile-sidebar-overlay')) {
        onMobileToggle(false);
      }
    };

    if (isMobileOpen) {
      document.addEventListener('click', handleOverlayClick);
      return () => document.removeEventListener('click', handleOverlayClick);
    }
  }, [isMobileOpen, onMobileToggle]);

  // A phone drawer is full width. Opening it while collapsed would otherwise
  // leave a 70px icon rail covering the page.
  useEffect(() => {
    if (isMobileOpen) setIsCollapsed(false);
  }, [isMobileOpen]);

  // Notify parent when sidebar state changes
  useEffect(() => {
    if (onSidebarToggle) {
      onSidebarToggle(isCollapsed);
    }
  }, [isCollapsed, onSidebarToggle]);

  // Add effect to refresh when currentSessionId changes (new session created)
  useEffect(() => {
    if (currentSessionId && authToken) {
      // Small delay to ensure the session is saved to database
      const timer = setTimeout(() => {
        fetchChatSessions();
      }, 200);
      return () => clearTimeout(timer);
    }
  }, [currentSessionId, authToken]);

  // Refresh session list when parent signals a message exchange completed
  useEffect(() => {
    if (refreshTrigger > 0 && authToken) {
      fetchChatSessions();
    }
  }, [refreshTrigger]);


  const fetchChatSessions = async () => {
    try {
      const response = await fetch(`${process.env.REACT_APP_API_URL}/api/chat-sessions`, {
        headers: {
          'Authorization': `Bearer ${authToken}`,
          'Content-Type': 'application/json'
        }
      });

      if (response.ok) {
        const sessions = await response.json();
        setChatSessions(sessions);
      } else {
        console.error('Failed to fetch chat sessions');
      }
    } catch (error) {
      console.error('Error fetching chat sessions:', error);
    } finally {
      setIsLoading(false);
    }
  };

  const handleNewChat = async () => {
    setIsCreatingNewChat(true);
    
    try {
      // Call the parent's new chat handler and wait for it to complete
      await onNewChat();
      
      // Refresh the sessions list immediately after new chat is created
      // The parent should have updated currentSessionId by now
      await fetchChatSessions();
      
    } catch (error) {
      console.error('Error creating new chat:', error);
      // Optionally show an error message to the user
    } finally {
      setIsCreatingNewChat(false);
    }
  };

  const handleDeleteSession = async (sessionId, event) => {
    event.stopPropagation();
    
    if (window.confirm('Are you sure you want to delete this chat?')) {
      try {
        const response = await fetch(`${process.env.REACT_APP_API_URL}/api/chat-sessions/${sessionId}`, {
          method: 'DELETE',
          headers: {
            'Authorization': `Bearer ${authToken}`,
            'Content-Type': 'application/json'
          }
        });

        if (response.ok) {
          setChatSessions(prev => prev.filter(session => session.id !== sessionId));
          if (currentSessionId === sessionId) {
            onCurrentSessionDeleted?.();
          }
        }
      } catch (error) {
        console.error('Error deleting chat session:', error);
      }
    }
  };

  const toggleSidebar = () => {
    // On a phone the sidebar is an overlay. Collapsing it to a rail covers
    // the page, so the same control closes the drawer instead.
    if (window.matchMedia('(max-width: 768px)').matches) {
      onMobileToggle?.(false);
      return;
    }
    setIsCollapsed(!isCollapsed);
    // Close user menu when collapsing
    if (!isCollapsed) {
      setShowUserMenu(false);
      setShowAppearanceMenu(false);
    }
  };

  const filteredSessions = chatSessions.filter(session =>
    session.title.toLowerCase().includes(searchTerm.toLowerCase())
  );

  const formatDate = (dateString) => {
    const date = new Date(dateString);
    const now = new Date();
    const diffTime = Math.abs(now - date);
    const diffDays = Math.ceil(diffTime / (1000 * 60 * 60 * 24));

    if (diffDays === 1) return 'Today';
    if (diffDays === 2) return 'Yesterday';
    if (diffDays <= 7) return `${diffDays - 1} days ago`;
    return date.toLocaleDateString();
  };

  return (
    <>
      <div className={`sidebar ${isCollapsed ? 'collapsed' : ''} ${isMobileOpen ? 'mobile-open' : ''}`}>
        {/* Header */}
        <div className="sidebar-header">
          {!isCollapsed && (
            <>
              <div className="sidebar-brand" aria-label={config?.app?.title || 'Cybersecurity Advisor'}>
                <div className="sidebar-brand-mark" aria-hidden="true">
                  <img src="/brand/cybersecurity-advisor-mark.png" alt="" />
                </div>
                <div className="sidebar-brand-text">
                  <span className="sidebar-brand-title">
                    {config?.app?.title || 'Cybersecurity Advisor'}
                  </span>
                  {config?.app?.subtitle ? (
                    <span className="sidebar-brand-subtitle">{config.app.subtitle}</span>
                  ) : null}
                </div>
              </div>
              <div className="user-section">
                <div className="user-info">
                  <div
                    className="user-avatar"
                    onClick={() => onAvatarChange && setShowAvatarPicker(true)}
                    style={{
                      cursor: onAvatarChange ? 'pointer' : undefined,
                      backgroundColor: currentAvatar?.bg || undefined,
                      color: currentAvatar?.color || undefined,
                    }}
                    title={onAvatarChange ? 'Change avatar' : undefined}
                  >
                    <AvatarIcon size={20} />
                  </div>
                  <div className="user-details">
                    <span className="user-name">
                      {isGuest
                        ? `Guest Explorer · ${guestStyleLabel}`
                        : `${user.firstName} ${user.lastName}`}
                    </span>
                    <span className="user-email">
                      {isGuest ? 'Demo session — sample data loaded' : user.email}
                    </span>
                    {statedGoal ? (
                      <span className="user-stated-goal" title={statedGoal}>
                        {statedGoal}
                      </span>
                    ) : null}
                  </div>
                </div>
                
                <div style={{ display: 'flex', alignItems: 'center', gap: '4px' }}>
                  {/* Toggle button next to user menu when expanded */}
                  <button 
                    className="sidebar-toggle"
                    onClick={toggleSidebar} 
                    title="Collapse sidebar"
                  >
                    <PanelLeft size={18} />
                  </button>
                  
                  <div className="user-menu-container">
                    <button 
                      className="user-menu-button"
                      onClick={() => {
                        setShowUserMenu(!showUserMenu);
                        setShowAppearanceMenu(false);
                      }}
                    >
                      <MoreVertical size={16} />
                    </button>
                    
                    {showUserMenu && (
                      <div className="user-menu">
                        <button className="user-menu-item" onClick={() => { setShowUserMenu(false); setShowAppearanceMenu(false); setShowAvatarPicker(true); }}>
                          <User size={16} />
                          <span>Change Avatar</span>
                        </button>
                        <button className="user-menu-item" onClick={() => { setShowUserMenu(false); setShowAppearanceMenu(false); if (onOpenProfile) onOpenProfile(); }}>
                          <UserCircle size={16} />
                          <span>About You</span>
                        </button>
                        <button
                          className="user-menu-item"
                          onClick={() => {
                            setShowUserMenu(false);
                            setShowAppearanceMenu(false);
                            window.dispatchEvent(new CustomEvent('open-user-guide'));
                          }}
                        >
                          <BookOpen size={16} />
                          <span>User Guide</span>
                        </button>
                        <button className="user-menu-item" onClick={() => { setShowUserMenu(false); setShowAppearanceMenu(false); if (onOpenAccount) onOpenAccount(); }}>
                          <KeyRound size={16} />
                          <span>Account</span>
                        </button>
                        <button className="user-menu-item" onClick={() => { setShowUserMenu(false); setShowAppearanceMenu(false); if (onOpenClearData) onOpenClearData(); }}>
                          <DatabaseZap size={16} />
                          <span>Clear User Data</span>
                        </button>
                        {isGuest && onRemoveSampleData && (
                          <button
                            className="user-menu-item"
                            onClick={() => { setShowUserMenu(false); setShowAppearanceMenu(false); onRemoveSampleData(); }}
                          >
                            <Eraser size={16} />
                            <span>Remove all sample data</span>
                          </button>
                        )}
                        <button className="user-menu-item" onClick={() => { setShowUserMenu(false); setShowAppearanceMenu(false); setShowModels(true); }}>
                          <Cpu size={16} />
                          <span>Models</span>
                        </button>
                        {onOpenModelStatus && (
                          <button className="user-menu-item" onClick={() => { setShowUserMenu(false); setShowAppearanceMenu(false); onOpenModelStatus(); }}>
                            <Activity size={16} />
                            <span>Model Status</span>
                          </button>
                        )}
                        <div className="user-menu-appearance">
                          <button
                            className="user-menu-item"
                            onClick={() => setShowAppearanceMenu((open) => !open)}
                            aria-expanded={showAppearanceMenu}
                          >
                            {preference === 'dark' ? <Moon size={16} /> : preference === 'light' ? <Sun size={16} /> : <Monitor size={16} />}
                            <span>Appearance{preference === 'system' ? ' · System' : ''}</span>
                            <ChevronRight size={14} className={`appearance-chevron ${showAppearanceMenu ? 'open' : ''}`} />
                          </button>
                          {showAppearanceMenu && (
                            <div className="appearance-options" role="group" aria-label="Appearance">
                              {APPEARANCE_OPTIONS.map(({ value, label, Icon }) => (
                                <button
                                  key={value}
                                  type="button"
                                  className={`user-menu-item appearance-option ${preference === value ? 'active' : ''}`}
                                  onClick={() => {
                                    setThemePreference(value);
                                    setShowAppearanceMenu(false);
                                    setShowUserMenu(false);
                                  }}
                                >
                                  <Icon size={16} />
                                  <span>{label}</span>
                                  {preference === value && <Check size={14} className="appearance-check" />}
                                </button>
                              ))}
                            </div>
                          )}
                        </div>
                        <button className="user-menu-item sign-out" onClick={onSignOut}>
                          <LogOut size={16} />
                          <span>Sign Out</span>
                        </button>
                      </div>
                    )}
                  </div>
                </div>
              </div>

            </>
          )}

          {isCollapsed && (
            <div className="collapsed-header">
              <div
                className="sidebar-brand-mark collapsed-brand-mark"
                title={config?.app?.title || 'Cybersecurity Advisor'}
                aria-label={config?.app?.title || 'Cybersecurity Advisor'}
              >
                <img src="/brand/cybersecurity-advisor-mark.png" alt="" />
              </div>
              {/* Toggle button replaces user avatar when collapsed */}
              <button 
                className="collapsed-toggle-avatar"
                onClick={toggleSidebar} 
                title="Expand sidebar"
              >
                <PanelLeft size={20} />
              </button>
              <button
                className="collapsed-new-chat"
                onClick={handleNewChat}
                title="New Chat"
                disabled={isCreatingNewChat}
              >
                <SquarePen size={20} />
              </button>
              {onNavigateToJourney && (
                <button
                  className="collapsed-new-chat"
                  onClick={onNavigateToJourney}
                  title="Journey"
                >
                  <Map size={20} />
                </button>
              )}
            </div>
          )}
        </div>

        {/* Search + New Chat - only show when expanded */}
        {!isCollapsed && (
          <div className="sidebar-search">
            <div className="search-container">
              <Search size={16} className="search-icon" />
              <input
                type="text"
                placeholder="Search chats..."
                value={searchTerm}
                onChange={(e) => setSearchTerm(e.target.value)}
                className="search-input"
              />
            </div>
            <button
              className="new-chat-icon-btn"
              onClick={handleNewChat}
              disabled={isCreatingNewChat}
              title={isCreatingNewChat ? 'Creating...' : 'New Chat'}
            >
              <SquarePen size={18} />
            </button>
            {onNavigateToJourney && (
              <button
                className="new-chat-icon-btn"
                onClick={onNavigateToJourney}
                title="Journey"
                style={isOnJourney ? { color: 'var(--accent-primary)' } : undefined}
              >
                <Map size={18} />
              </button>
            )}
          </div>
        )}

        {/* Chat Sessions */}
        <div className="chat-sessions">
          {!isCollapsed && (
            <div className="chat-history-label">Chat history</div>
          )}
          {isLoading ? (
            <div className="loading-sessions">
              <div className="loading-spinner"></div>
              {!isCollapsed && <span>Loading chats...</span>}
            </div>
          ) : isCreatingNewChat ? (
            <div className="loading-sessions">
              <div className="loading-spinner"></div>
              {!isCollapsed && <span>Creating new chat...</span>}
            </div>
          ) : filteredSessions.length === 0 ? (
            <div className="no-sessions">
              {!isCollapsed && (searchTerm ? 'No chats found' : 'No chats yet')}
            </div>
          ) : (
            <div className="sessions-list">
              {filteredSessions.map((session) => (
                <div
                  key={session.id}
                  className={`session-item ${currentSessionId === session.id ? 'active' : ''} ${isCollapsed ? 'collapsed' : ''}`}
                  onClick={() => onSelectSession(session.id)}
                  title={isCollapsed ? session.title : ''}
                >
                  <div className="session-content">
                    <div className="session-icon">
                      <MessageSquare size={16} />
                    </div>
                    {!isCollapsed && (
                      <div className="session-details">
                        <div className="session-title">{session.title}</div>
                        <div className="session-meta">
                          <span className="session-date">{formatDate(session.updated_at)}</span>
                          <span className="session-messages">{session.message_count} messages</span>
                        </div>
                      </div>
                    )}
                  </div>
                  
                  {!isCollapsed && (
                    <button
                      className="session-menu-button"
                      onClick={(e) => handleDeleteSession(session.id, e)}
                    >
                      <Trash2 size={14} />
                    </button>
                  )}
                </div>
              ))}
            </div>
          )}
        </div>

        {/* Footer */}
        <div className={`sidebar-footer ${isCollapsed ? 'collapsed' : ''}`}>
          <a 
            href="https://neon.ai" 
            target="_blank" 
            rel="noopener noreferrer" 
            className="sidebar-neon-link"
            title="Neon.ai"
          >
            <img src="/neon-logo.png" alt="" className="sidebar-neon-logo" />
            {!isCollapsed && <span className="sidebar-neon-text">Neon.ai</span>}
          </a>
          {!isCollapsed && <CopyrightNotice variant="sidebar" />}
          {!isCollapsed && <BuildStamp />}
        </div>
      </div>
      
      {showModels && (
        <ModelAssignmentsModal authToken={authToken} onClose={() => setShowModels(false)} />
      )}

      {showAvatarPicker && (
        <UserAvatarPicker
          options={avatarOptions}
          currentId={userAvatarId}
          onSelect={(id) => { onAvatarChange?.(id); setShowAvatarPicker(false); }}
          onClose={() => setShowAvatarPicker(false)}
        />
      )}

      {isMobileOpen && (
        <div 
          className="mobile-sidebar-overlay visible" 
          onClick={() => onMobileToggle(false)}
        />
      )}
    </>
  );
};

export default Sidebar;