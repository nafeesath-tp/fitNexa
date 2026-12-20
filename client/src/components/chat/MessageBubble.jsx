/**
 * MessageBubble.jsx — A single message in the chat window.
 */
import { useEffect, useState } from 'react';
import { Download, Flag, Check, CheckCheck, X, Maximize2 } from 'lucide-react';
import { format } from 'date-fns';
import { chatApi } from '../../services/chatApi';
import toast from 'react-hot-toast';

const IMAGE_EXT_REGEX = /\.(jpe?g|png|gif|webp|bmp|svg)(\?.*)?$/i;
const VIDEO_EXT_REGEX = /\.(mp4|mov|webm)(\?.*)?$/i;

const isImageAttachment = (fileName, fileUrl) => {
  if (fileName && IMAGE_EXT_REGEX.test(fileName)) return true;
  if (fileUrl && IMAGE_EXT_REGEX.test(fileUrl)) return true;
  return Boolean(fileUrl && fileUrl.includes('/image/upload/') && !VIDEO_EXT_REGEX.test(fileName || ''));
};

const isVideoAttachment = (fileName, fileUrl) =>
  Boolean((fileName && VIDEO_EXT_REGEX.test(fileName)) || (fileUrl && VIDEO_EXT_REGEX.test(fileUrl)));

export default function MessageBubble({ message, isMine, onMediaLoad }) {
  const [reporting, setReporting] = useState(false);
  const [reported, setReported] = useState(false);
  const [imgError, setImgError] = useState(false);
  const [lightboxOpen, setLightboxOpen] = useState(false);

  const isImage = Boolean(message.file_url) && isImageAttachment(message.file_name, message.file_url) && !imgError;
  const isVideo = Boolean(message.file_url) && !isImage && isVideoAttachment(message.file_name, message.file_url);

  useEffect(() => {
    if (!lightboxOpen) return undefined;
    const handleKeyDown = (e) => {
      if (e.key === 'Escape') setLightboxOpen(false);
    };
    document.addEventListener('keydown', handleKeyDown);
    return () => document.removeEventListener('keydown', handleKeyDown);
  }, [lightboxOpen]);

  const handleReport = async () => {
    const reason = prompt('Reason for reporting this message:');
    if (!reason?.trim()) return;
    setReporting(true);
    try {
      await chatApi.reportMessage(message.id, reason.trim());
      setReported(true);
      toast.success('Message reported to admin.');
    } catch {
      toast.error('Failed to report message.');
    } finally {
      setReporting(false);
    }
  };

  return (
    <>
      <div className={`flex items-end gap-2 mb-3 ${isMine ? 'flex-row-reverse' : 'flex-row'}`}>
        {/* Bubble */}
        <div
          className={`group relative max-w-[75%] sm:max-w-[70%] rounded-2xl shadow-sm ${
            isImage ? 'p-1.5 pb-2' : 'px-4 py-2.5'
          } ${
            isMine
              ? 'bg-gradient-to-br from-primary to-violet-600 text-white rounded-br-none'
              : 'bg-white/10 text-white rounded-bl-none border border-white/10'
          }`}
        >
          {/* Image attachment */}
          {isImage && (
            <div className="relative overflow-hidden rounded-xl bg-black/20">
              <img
                src={message.file_url}
                alt={message.file_name || 'Shared image'}
                onLoad={() => onMediaLoad?.()}
                onError={() => setImgError(true)}
                onClick={() => setLightboxOpen(true)}
                className="block max-w-[240px] sm:max-w-[280px] max-h-72 w-full object-cover rounded-xl cursor-pointer hover:opacity-95 transition-opacity"
              />
              <button
                type="button"
                onClick={() => setLightboxOpen(true)}
                className="absolute top-2 right-2 p-1.5 rounded-lg bg-black/60 text-white opacity-0 group-hover:opacity-100 transition-opacity hover:bg-black/80"
                title="View full image"
              >
                <Maximize2 className="w-3.5 h-3.5" />
              </button>
            </div>
          )}

          {/* Video attachment */}
          {isVideo && (
            <video
              src={message.file_url}
              controls
              onLoadedData={() => onMediaLoad?.()}
              className="mt-1 rounded-xl max-w-[240px] sm:max-w-[280px] max-h-72 w-full bg-black/40"
            />
          )}

          {/* Non-media file or fallback download */}
          {message.file_url && !isImage && !isVideo && (
            <a
              href={message.file_url}
              target="_blank"
              rel="noopener noreferrer"
              download={message.file_name || true}
              className={`flex items-center gap-2 mt-1 text-xs underline ${
                isMine ? 'text-white/80 hover:text-white' : 'text-primary hover:text-primary/80'
              }`}
            >
              <Download className="w-3.5 h-3.5 flex-shrink-0" />
              <span className="truncate max-w-[200px]">
                {message.file_name || 'Download file'}
              </span>
            </a>
          )}

          {/* Text content */}
          {message.content && (
            <p className={`text-sm leading-relaxed whitespace-pre-wrap break-words ${isImage ? 'px-2 pt-2' : ''}`}>
              {message.content}
            </p>
          )}

          {/* Timestamp + read receipts */}
          <div className={`flex items-center gap-1 mt-1 ${isImage ? 'px-2' : ''} ${isMine ? 'justify-end' : 'justify-start'}`}>
            <span className="text-[10px] opacity-60">
              {format(new Date(message.created_at), 'HH:mm')}
            </span>
            {isMine && (
              message.is_read
                ? <CheckCheck className="w-3 h-3 text-blue-300" />
                : <Check className="w-3 h-3 opacity-50" />
            )}
          </div>

          {/* Report button — only for other person's messages */}
          {!isMine && !reported && (
            <button
              type="button"
              onClick={handleReport}
              disabled={reporting}
              className="absolute -right-6 top-1 opacity-0 group-hover:opacity-100 transition-opacity text-gray-500 hover:text-red-400"
              title="Report message"
            >
              <Flag className="w-3.5 h-3.5" />
            </button>
          )}
        </div>
      </div>

      {/* Full-size Image Lightbox */}
      {lightboxOpen && (
        <div
          className="fixed inset-0 z-50 bg-black/85 backdrop-blur-sm flex items-center justify-center p-4"
          onClick={() => setLightboxOpen(false)}
        >
          <div className="relative max-w-4xl max-h-[90vh] flex flex-col items-center gap-3" onClick={(e) => e.stopPropagation()}>
            <div className="flex items-center justify-end gap-2 w-full">
              <a
                href={message.file_url}
                target="_blank"
                rel="noopener noreferrer"
                download={message.file_name || true}
                className="flex items-center gap-1.5 px-3 py-1.5 rounded-lg bg-white/10 hover:bg-white/20 text-white text-xs font-medium transition-colors"
              >
                <Download className="w-4 h-4" />
                Download
              </a>
              <button
                type="button"
                onClick={() => setLightboxOpen(false)}
                className="p-1.5 rounded-lg bg-white/10 hover:bg-white/20 text-white transition-colors"
                aria-label="Close image preview"
              >
                <X className="w-5 h-5" />
              </button>
            </div>
            <img
              src={message.file_url}
              alt={message.file_name || 'Chat image'}
              className="max-w-full max-h-[80vh] rounded-xl object-contain shadow-2xl"
            />
            {message.file_name && (
              <span className="text-xs text-gray-300">{message.file_name}</span>
            )}
          </div>
        </div>
      )}
    </>
  );
}
