import React, { useState, useEffect, useCallback, useMemo, useRef } from 'react';
import { useParams, useNavigate } from 'react-router-dom';
import { useAuthStore } from '../stores/authStore';
import { videoSessionsApi } from '../services/videoSessionsApi';
import { confirmDialog, alertDialog } from '../components/ui/CustomAlert';
import {
  LiveKitRoom,
  VideoConference,
  PreJoin,
} from '@livekit/components-react';
import { MediaDeviceFailure } from 'livekit-client';
import '@livekit/components-styles';

const PREJOIN_DEFAULTS = {
  videoEnabled: true,
  audioEnabled: true,
};

const DEVICE_ERROR_NAMES = new Set([
  'NotAllowedError',
  'PermissionDeniedError',
  'NotFoundError',
  'DevicesNotFoundError',
  'NotReadableError',
  'TrackStartError',
  'OverconstrainedError',
]);

const describeMediaError = (failureOrError, kind) => {
  const deviceLabel =
    kind === 'videoinput'
      ? 'Camera'
      : kind === 'audioinput'
        ? 'Microphone'
        : 'Camera / Microphone';

  const failure =
    typeof failureOrError === 'string'
      ? failureOrError
      : MediaDeviceFailure.getFailure(failureOrError);

  if (failure === MediaDeviceFailure.PermissionDenied) {
    return {
      title: `${deviceLabel} Permission Blocked`,
      message:
        `Your browser or Windows privacy settings blocked ${deviceLabel.toLowerCase()} access. Click the lock/info icon next to the address bar to allow Camera and Microphone, and check Windows Settings → Privacy & security → Camera / Microphone.`,
    };
  }
  if (failure === MediaDeviceFailure.DeviceInUse) {
    return {
      title: `${deviceLabel} Already In Use`,
      message:
        `Windows allows only one browser tab or app to access a camera at a time. Turn off Camera on the preview screen (or close the other app using it) so you can still join with Microphone and chat.`,
    };
  }
  if (failure === MediaDeviceFailure.NotFound) {
    return {
      title: `No ${deviceLabel} Found`,
      message:
        `No working ${deviceLabel.toLowerCase()} device was detected on this computer. Check your hardware connection or Windows sound/camera settings.`,
    };
  }
  return {
    title: `${deviceLabel} Unavailable`,
    message:
      failureOrError?.message ||
      `Could not start ${deviceLabel.toLowerCase()}. Check browser permissions and make sure no other window is holding the device.`,
  };
};

const SessionTimer = ({ startedAt }) => {
  const [duration, setDuration] = useState(0);

  useEffect(() => {
    if (!startedAt) return;
    const start = new Date(startedAt).getTime();

    const interval = setInterval(() => {
      setDuration(Math.floor((Date.now() - start) / 1000));
    }, 1000);

    return () => clearInterval(interval);
  }, [startedAt]);

  const mins = Math.floor(duration / 60).toString().padStart(2, '0');
  const secs = (duration % 60).toString().padStart(2, '0');

  return <div className="text-white font-mono text-xl">{mins}:{secs}</div>;
};

const VideoSessionRoom = () => {
  const { sessionId } = useParams();
  const { role } = useAuthStore();
  const navigate = useNavigate();

  const [preJoinComplete, setPreJoinComplete] = useState(false);
  const [userChoices, setUserChoices] = useState({
    videoEnabled: true,
    audioEnabled: true,
    videoDeviceId: undefined,
    audioDeviceId: undefined,
  });
  const [preJoinError, setPreJoinError] = useState(null);
  const [sessionInfo, setSessionInfo] = useState(null);
  const [connectionDetails, setConnectionDetails] = useState(null);
  const [error, setError] = useState(null);
  const lastDeviceAlertRef = useRef(0);

  const isTrainer = role === 'TRAINER';

  const fetchSessionData = useCallback(async () => {
    try {
      const data = await videoSessionsApi.getSessionDetails(sessionId);
      setSessionInfo(data);
    } catch (err) {
      console.error(err);
      setError("Failed to load session details.");
    }
  }, [sessionId]);

  useEffect(() => {
    fetchSessionData();
  }, [fetchSessionData]);

  // If client and waiting, poll every 5 seconds until LIVE
  useEffect(() => {
    let interval;

    const terminalStatuses = ['LIVE', 'ENDED', 'CANCELLED', 'NO_SHOW'];

    if (
      preJoinComplete &&
      sessionInfo &&
      !terminalStatuses.includes(sessionInfo.status) &&
      !isTrainer
    ) {
      interval = setInterval(() => {
        fetchSessionData();
      }, 5000);
    }

    return () => clearInterval(interval);
  }, [
    preJoinComplete,
    sessionInfo?.status,
    isTrainer,
    fetchSessionData
  ]);
  // When session is LIVE (or if trainer is ready to start), get the token
  // Handle trainer and client connection
  useEffect(() => {
    if (connectionDetails || !preJoinComplete || !sessionInfo) {
      return;
    }

    let joinTimeout;
    let startTimeout;
    let cancelled = false;

    const connect = async () => {
      try {
        if (isTrainer) {
          const startAt = new Date(
            sessionInfo.session_start_at
          ).getTime();

          if (!startAt || Number.isNaN(startAt)) {
            throw new Error("Invalid session start time.");
          }

          // Trainer can join 5 minutes before the session.
          const allowedJoinAt = startAt - 5 * 60 * 1000;
          const joinDelay = Math.max(
            0,
            allowedJoinAt - Date.now()
          );

          joinTimeout = setTimeout(async () => {
            try {
              if (cancelled) return;

              // Get LiveKit token first.
              const tokenData =
                await videoSessionsApi.joinSession(sessionId);

              if (cancelled) return;

              setConnectionDetails(tokenData);

              // Start the actual session at scheduled time.
              const startDelay = Math.max(
                0,
                startAt - Date.now()
              );

              startTimeout = setTimeout(async () => {
                try {
                  if (cancelled) return;

                  await videoSessionsApi.startSession(sessionId);
                  await fetchSessionData();
                } catch (err) {
                  console.error("Session start error:", err);
                  if (!cancelled) {
                    setError("Failed to start the session.");
                  }
                }
              }, startDelay);

            } catch (err) {
              console.error("Trainer join error:", err);

              if (!cancelled) {
                setError(
                  err.response?.data?.detail ||
                  err.response?.data?.error ||
                  "Failed to join session."
                );
              }
            }
          }, joinDelay);

        } else if (sessionInfo.status === 'LIVE') {
          // Client joins only after trainer starts the session.
          const tokenData =
            await videoSessionsApi.joinSession(sessionId);

          if (!cancelled) {
            setConnectionDetails(tokenData);
          }
        }

      } catch (err) {
        console.error(err);

        if (!cancelled) {
          setError(
            err.response?.data?.detail ||
            err.response?.data?.error ||
            err.message ||
            "Failed to join session."
          );
        }
      }
    };

    connect();

    return () => {
      cancelled = true;
      clearTimeout(joinTimeout);
      clearTimeout(startTimeout);
    };

  }, [
    preJoinComplete,
    sessionInfo?.status,
    sessionInfo?.session_start_at,
    isTrainer,
    sessionId,
    fetchSessionData
  ]);
  const handleEndSession = async () => {
    const confirmed = await confirmDialog({
      title: "End Video Session",
      message: "Are you sure you want to end this video session? All participants will be disconnected.",
      confirmText: "End Session",
      variant: "danger",
    });
    if (confirmed) {
      try {
        await videoSessionsApi.endSession(sessionId);
        navigate(isTrainer ? '/trainer/sessions' : '/client/booking');
      } catch (err) {
        console.error(err);
        alertDialog({
          title: "Session Error",
          message: "Failed to end session. Please try again.",
          variant: "danger",
        });
      }
    }
  };

  const handleLeave = useCallback(() => {
    navigate(isTrainer ? '/trainer/sessions' : '/client/booking');
  }, [navigate, isTrainer]);

  const handlePreJoinError = useCallback((err) => {
    console.error("PreJoin Media Error:", err);
    setPreJoinError(describeMediaError(err));
  }, []);

  const handleMediaDeviceFailure = useCallback((failure, kind) => {
    console.error("LiveKit MediaDeviceFailure:", failure, kind);
    const now = Date.now();
    // Avoid stacking two modals if both audio and video fail on join at once
    if (now - lastDeviceAlertRef.current < 1500) return;
    lastDeviceAlertRef.current = now;

    const info = describeMediaError(failure, kind);
    alertDialog({
      title: info.title,
      message: info.message,
      variant: "warning",
    });
  }, []);

  const handleLiveKitError = useCallback((e) => {
    console.error("LiveKit Error:", e);
    // MediaDevicesError is already surfaced cleanly via handleMediaDeviceFailure
    if (e?.name && DEVICE_ERROR_NAMES.has(e.name)) {
      return;
    }
    const msg = e?.message || "";
    if (msg.toLowerCase().includes("permission") || msg.toLowerCase().includes("notallowed") || msg.toLowerCase().includes("device")) {
      const info = describeMediaError(e);
      alertDialog({
        title: info.title,
        message: info.message,
        variant: "warning",
      });
    } else {
      alertDialog({
        title: "LiveKit Connection Error",
        message: msg || "An unexpected error occurred while connecting to video.",
        variant: "danger",
      });
    }
  }, []);

  const videoOption = useMemo(() => {
    if (!userChoices.videoEnabled) return false;
    if (userChoices.videoDeviceId && userChoices.videoDeviceId !== 'default') {
      return { deviceId: { ideal: userChoices.videoDeviceId } };
    }
    return true;
  }, [userChoices.videoEnabled, userChoices.videoDeviceId]);

  const audioOption = useMemo(() => {
    if (!userChoices.audioEnabled) return false;
    if (userChoices.audioDeviceId && userChoices.audioDeviceId !== 'default') {
      return { deviceId: { ideal: userChoices.audioDeviceId } };
    }
    return true;
  }, [userChoices.audioEnabled, userChoices.audioDeviceId]);

  if (error) {
    return (
      <div className="min-h-screen bg-gray-900 flex items-center justify-center p-4 text-white">
        <div className="bg-red-500/10 border border-red-500 p-6 rounded-lg text-center">
          <p className="text-xl mb-4 text-red-500">{error}</p>
          <button onClick={() => navigate('/')} className="bg-white text-gray-900 px-4 py-2 rounded font-medium hover:bg-gray-200">
            Return to Dashboard
          </button>
        </div>
      </div>
    );
  }

  if (!sessionInfo) {
    return <div className="min-h-screen bg-gray-900 flex items-center justify-center text-white">Loading session...</div>;
  }

  if (sessionInfo.status === 'ENDED') {
    return (
      <div className="min-h-screen bg-gray-900 flex items-center justify-center text-white p-4 text-center">
        <div>
          <h2 className="text-3xl font-bold mb-2">Session Ended</h2>
          <p className="text-gray-400 mb-6">This video session has concluded.</p>
          <button onClick={() => navigate(isTrainer ? '/trainer/sessions' : '/client/booking')} className="bg-primary text-white px-6 py-2 rounded font-medium hover:bg-primary-dark">
            Return to Dashboard
          </button>
        </div>
      </div>
    );
  }
  if (['CANCELLED', 'NO_SHOW'].includes(sessionInfo.status)) {
    const isCancelled = sessionInfo.status === 'CANCELLED';

    return (
      <div className="min-h-screen bg-gray-900 flex items-center justify-center text-white p-4 text-center">
        <div>
          <h2 className="text-3xl font-bold mb-2">
            {isCancelled ? 'Session Cancelled' : 'Session Not Attended'}
          </h2>

          <p className="text-gray-400 mb-6">
            {isCancelled
              ? 'This video session has been cancelled.'
              : 'This session was marked as a no-show.'}
          </p>

          <button
            onClick={() =>
              navigate(isTrainer ? '/trainer/sessions' : '/client/booking')
            }
            className="bg-primary text-white px-6 py-2 rounded font-medium hover:bg-primary-dark"
          >
            Return to Dashboard
          </button>
        </div>
      </div>
    );
  }

  // Phase 1: PreJoin
  if (!preJoinComplete) {
    return (
      <div className="min-h-screen bg-gray-900 flex flex-col items-center justify-center p-4">
        <div className="mb-8 text-center">
          <h1 className="text-3xl font-bold text-white mb-2">Join Video Session</h1>
          <p className="text-gray-400">Configure your devices before entering.</p>
        </div>
        {preJoinError && (
          <div className="max-w-2xl w-full mb-4 bg-amber-500/10 border border-amber-500/40 text-amber-200 rounded-xl p-4 text-sm flex items-start justify-between gap-3">
            <div>
              <div className="font-bold text-amber-400 mb-1">{preJoinError.title}</div>
              <p>{preJoinError.message}</p>
            </div>
            <button
              type="button"
              onClick={() => setPreJoinError(null)}
              className="text-amber-300 hover:text-white text-xs font-bold px-2 py-1"
              aria-label="Dismiss"
            >
              ✕
            </button>
          </div>
        )}
        <div className="max-w-2xl w-full bg-gray-800 rounded-xl overflow-hidden shadow-2xl p-6 livekit-prejoin-wrapper" data-lk-theme="default">
          <PreJoin
            defaults={PREJOIN_DEFAULTS}
            persistUserChoices={false}
            onError={handlePreJoinError}
            onSubmit={(values) => {
              if (values) {
                setUserChoices({
                  videoEnabled: values.videoEnabled ?? true,
                  audioEnabled: values.audioEnabled ?? true,
                  videoDeviceId: values.videoDeviceId,
                  audioDeviceId: values.audioDeviceId,
                });
              }
              setPreJoinComplete(true);
            }}
            onValidate={() => true}
          />
        </div>
      </div>
    );
  }

  // Phase 2: Client waiting for Trainer
  if (!isTrainer && sessionInfo.status !== 'LIVE' && !connectionDetails) {
    return (
      <div className="min-h-screen bg-gray-900 flex flex-col items-center justify-center p-4 text-center">
        <div className="animate-pulse mb-6">
          <div className="w-20 h-20 bg-primary/20 rounded-full flex items-center justify-center">
            <svg className="w-10 h-10 text-primary" fill="none" stroke="currentColor" viewBox="0 0 24 24" xmlns="http://www.w3.org/2000/svg">
              <path strokeLinecap="round" strokeLinejoin="round" strokeWidth={2} d="M12 8v4l3 3m6-3a9 9 0 11-18 0 9 9 0 0118 0z" />
            </svg>
          </div>
        </div>
        <h2 className="text-3xl font-bold text-white mb-2">Waiting for Trainer</h2>
        <p className="text-gray-400 max-w-md">The session hasn't started yet. We'll automatically connect you once the trainer joins.</p>
      </div>
    );
  }

  // Phase 3: Connected to Room
  if (connectionDetails) {
    return (
      <div className="h-screen w-screen bg-black overflow-hidden relative">
        {/* Custom Header Overlay */}
        <div className="absolute top-0 left-0 w-full z-50 p-3 sm:p-4 flex justify-between items-center pointer-events-none bg-gradient-to-b from-black/80 to-transparent">
          <div className="flex items-center gap-2 sm:gap-4">
            <div className="bg-red-500 text-white text-[10px] sm:text-xs font-bold px-2 py-0.5 sm:py-1 rounded animate-pulse">
              {sessionInfo.status === 'LIVE' ? 'LIVE' : 'WAITING'}
            </div>
            <div className="text-white text-xs sm:text-sm font-medium truncate max-w-[120px] sm:max-w-none">
              {sessionInfo.session_type} SESSION
            </div>
          </div>
          <div className="pointer-events-auto flex items-center gap-3 sm:gap-6">
            <SessionTimer startedAt={sessionInfo.started_at} />
            {isTrainer && sessionInfo.status === 'LIVE' ? (
              <button
                onClick={handleEndSession}
                className="bg-red-600 hover:bg-red-700 text-white px-3 sm:px-4 py-1.5 sm:py-2 rounded text-xs sm:text-sm font-bold shadow-lg transition-colors"
              >
                End Session
              </button>
            ) : isTrainer ? (
              <span className="text-white text-sm">Waiting to start...</span>
            ) : (
              <button
                onClick={handleLeave}
                className="bg-gray-700 hover:bg-gray-600 text-white px-3 sm:px-4 py-1.5 sm:py-2 rounded text-xs sm:text-sm font-medium shadow-lg transition-colors"
              >
                Leave
              </button>
            )}
          </div>
        </div>

        {/* LiveKit Components */}
        <LiveKitRoom
          video={videoOption}
          audio={audioOption}
          connect={true}
          token={connectionDetails.token}
          serverUrl={connectionDetails.serverUrl || connectionDetails.server_url}
          onDisconnected={handleLeave}
          onMediaDeviceFailure={handleMediaDeviceFailure}
          onError={handleLiveKitError}
          style={{ height: '100%', width: '100%' }}
          data-lk-theme="default"
        >
          <VideoConference />
        </LiveKitRoom>
      </div>
    );
  }

  return <div className="min-h-screen bg-gray-900 flex items-center justify-center text-white">Connecting...</div>;
};

export default VideoSessionRoom;
