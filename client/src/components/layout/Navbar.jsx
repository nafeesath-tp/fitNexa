import React, { useState } from 'react';
import { Link, useLocation } from 'react-router-dom';
import Avatar from '../ui/Avatar';
import { Activity, Lock, Menu, X } from 'lucide-react';
import { cn } from '../../utils/cn';
import toast from 'react-hot-toast';

const Navbar = ({ 
  logoText, 
  logoPath = "/", 
  links = [], 
  profilePath = "/", 
  profileData = null, 
  onLogout,
  actions = null,
  notificationSlot = null,
  transparent = false,
  borderless = false,
}) => {
  const location = useLocation();
  const [mobileOpen, setMobileOpen] = useState(false);

  const handleLockedClick = (e, message) => {
    e.preventDefault();
    toast.error(message || 'Access restricted. Please upgrade your plan.');
  };

  return (
    <header className={cn(
      "sticky top-0 z-50 w-full",
      transparent ? "bg-transparent" : "bg-background"
    )}>
      <div className={cn(
        "mx-auto flex w-full max-w-7xl items-center justify-between py-4 px-4 sm:px-6 lg:px-8",
        !borderless && "border-b border-border/50"
      )}>
        {/* Logo Area */}
        <Link to={logoPath} className="flex items-center text-xl font-bold tracking-tight text-white hover:text-primary transition-colors">
          <Activity className="w-6 h-6 text-primary mr-2" />
          Fit<span className="text-primary">Nexa</span>
          {logoText && (
            <>
              <span className="mx-2 text-border/40">|</span>
              <span className="text-sm font-medium text-muted">{logoText}</span>
            </>
          )}
        </Link>

        {/* Desktop Navigation */}
        <nav className="hidden md:flex items-center gap-6 lg:gap-8">
          {links.map((link, idx) => {
            const isActive = location.pathname.startsWith(link.path);
            if (link.locked) {
              return (
                <div 
                  key={idx} 
                  className="flex items-center cursor-not-allowed text-sm font-medium text-gray-500 opacity-70"
                  onClick={(e) => handleLockedClick(e, link.lockMessage)}
                >
                  <Lock className="w-4 h-4 mr-1.5" />
                  {link.label}
                </div>
              );
            }
            return (
              <Link 
                key={idx} 
                to={link.path} 
                className={cn(
                  "text-sm font-medium transition-colors whitespace-nowrap",
                  isActive ? "text-primary" : "text-gray-300 hover:text-white"
                )}
              >
                {link.label}
              </Link>
            );
          })}
          
          {actions && (
            <div className="flex items-center gap-4 ml-2">
              {actions}
            </div>
          )}

          {notificationSlot}
          
          {onLogout && (
            <button 
              onClick={onLogout}
              className="text-sm font-medium text-danger hover:text-red-400 transition-colors"
            >
              Logout
            </button>
          )}
          
          {profileData && (
            <Link to={profilePath} className="hover:opacity-80 transition-opacity">
              <Avatar 
                image={profileData.image} 
                name={profileData.name || 'User'} 
                size="sm" 
              />
            </Link>
          )}
        </nav>

        {/* Mobile: right-side icons + hamburger */}
        <div className="flex md:hidden items-center gap-2">
          {notificationSlot}
          {profileData && (
            <Link to={profilePath} className="hover:opacity-80 transition-opacity">
              <Avatar image={profileData.image} name={profileData.name || 'User'} size="sm" />
            </Link>
          )}
          <button
            onClick={() => setMobileOpen(prev => !prev)}
            className="text-gray-300 hover:text-white p-1"
            aria-label="Toggle menu"
          >
            {mobileOpen ? <X className="w-6 h-6" /> : <Menu className="w-6 h-6" />}
          </button>
        </div>
      </div>

      {/* Mobile Dropdown Menu */}
      {mobileOpen && (
        <div className={cn(
          "md:hidden px-4 pb-4 space-y-2",
          transparent ? "bg-black/70 backdrop-blur-md" : "bg-background border-b border-border/50"
        )}>
          {links.map((link, idx) => {
            const isActive = location.pathname.startsWith(link.path);
            if (link.locked) {
              return (
                <div
                  key={idx}
                  className="flex items-center gap-2 px-3 py-2 rounded-lg text-sm font-medium text-gray-500 cursor-not-allowed opacity-70"
                  onClick={(e) => { handleLockedClick(e, link.lockMessage); setMobileOpen(false); }}
                >
                  <Lock className="w-4 h-4" />
                  {link.label}
                </div>
              );
            }
            return (
              <Link
                key={idx}
                to={link.path}
                onClick={() => setMobileOpen(false)}
                className={cn(
                  "block px-3 py-2 rounded-lg text-sm font-medium transition-colors",
                  isActive ? "text-primary bg-primary/10" : "text-gray-300 hover:text-white hover:bg-white/5"
                )}
              >
                {link.label}
              </Link>
            );
          })}

          {actions && (
            <div className="flex flex-col gap-2 pt-2 border-t border-border/30">
              {actions}
            </div>
          )}

          {onLogout && (
            <button
              onClick={() => { onLogout(); setMobileOpen(false); }}
              className="block w-full text-left px-3 py-2 rounded-lg text-sm font-medium text-danger hover:bg-red-500/10 transition-colors"
            >
              Logout
            </button>
          )}
        </div>
      )}
    </header>
  );
};

export default Navbar;
