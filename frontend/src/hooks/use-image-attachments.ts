"use client";

import {
  useState,
  useRef,
  useCallback,
  DragEvent,
  ChangeEvent,
  ClipboardEvent,
} from "react";

export const MAX_IMAGES = 4;
export const MAX_IMAGE_SIZE = 10 * 1024 * 1024; // 10MB
export const ACCEPTED_IMAGE_TYPES = [
  "image/jpeg",
  "image/png",
  "image/gif",
  "image/webp",
];

export interface UseImageAttachmentsReturn {
  images: string[];
  isDragging: boolean;
  fileInputRef: React.RefObject<HTMLInputElement>;
  processFiles: (files: FileList | File[]) => Promise<void>;
  handleFileSelect: (e: ChangeEvent<HTMLInputElement>) => void;
  handleRemoveImage: (index: number) => void;
  handleDragOver: (e: DragEvent) => void;
  handleDragLeave: (e: DragEvent) => void;
  handleDrop: (e: DragEvent) => void;
  handlePaste: (e: ClipboardEvent<HTMLTextAreaElement>) => void;
  handleAttachClick: () => void;
  clearImages: () => void;
  setImages: React.Dispatch<React.SetStateAction<string[]>>;
}

export function useImageAttachments(): UseImageAttachmentsReturn {
  const [images, setImages] = useState<string[]>([]);
  const [isDragging, setIsDragging] = useState(false);
  const fileInputRef = useRef<HTMLInputElement>(null);

  const processFiles = useCallback(
    async (files: FileList | File[]) => {
      const fileArray = Array.from(files);
      const validFiles = fileArray.filter((file) => {
        if (!ACCEPTED_IMAGE_TYPES.includes(file.type)) {
          return false;
        }
        if (file.size > MAX_IMAGE_SIZE) {
          return false;
        }
        return true;
      });

      const remainingSlots = MAX_IMAGES - images.length;
      const filesToProcess = validFiles.slice(0, remainingSlots);

      const newImages = await Promise.all(
        filesToProcess.map(
          (file) =>
            new Promise<string>((resolve, reject) => {
              const reader = new FileReader();
              reader.onload = () => resolve(reader.result as string);
              reader.onerror = reject;
              reader.readAsDataURL(file);
            })
        )
      );

      setImages((prev) => [...prev, ...newImages].slice(0, MAX_IMAGES));
    },
    [images.length]
  );

  const handleFileSelect = useCallback(
    (e: ChangeEvent<HTMLInputElement>) => {
      const files = e.target.files;
      if (files) {
        processFiles(files);
      }
      if (fileInputRef.current) {
        fileInputRef.current.value = "";
      }
    },
    [processFiles]
  );

  const handleRemoveImage = useCallback((index: number) => {
    setImages((prev) => prev.filter((_, i) => i !== index));
  }, []);

  const handleDragOver = useCallback((e: DragEvent) => {
    e.preventDefault();
    e.stopPropagation();
    setIsDragging(true);
  }, []);

  const handleDragLeave = useCallback((e: DragEvent) => {
    e.preventDefault();
    e.stopPropagation();
    setIsDragging(false);
  }, []);

  const handleDrop = useCallback(
    (e: DragEvent) => {
      e.preventDefault();
      e.stopPropagation();
      setIsDragging(false);

      const files = e.dataTransfer.files;
      if (files.length > 0) {
        processFiles(files);
      }
    },
    [processFiles]
  );

  const handlePaste = useCallback(
    (e: ClipboardEvent<HTMLTextAreaElement>) => {
      const items = e.clipboardData?.items;
      if (!items) return;

      const imageFiles: File[] = [];
      for (let i = 0; i < items.length; i++) {
        const item = items[i];
        if (item.type.startsWith("image/")) {
          const file = item.getAsFile();
          if (file) imageFiles.push(file);
        }
      }

      if (imageFiles.length > 0) {
        e.preventDefault();
        processFiles(imageFiles);
      }
    },
    [processFiles]
  );

  const handleAttachClick = useCallback(() => {
    fileInputRef.current?.click();
  }, []);

  const clearImages = useCallback(() => {
    setImages([]);
  }, []);

  return {
    images,
    isDragging,
    fileInputRef,
    processFiles,
    handleFileSelect,
    handleRemoveImage,
    handleDragOver,
    handleDragLeave,
    handleDrop,
    handlePaste,
    handleAttachClick,
    clearImages,
    setImages,
  };
}

let pendingImages: string[] | null = null;

export function storePendingImages(images: string[]): void {
  pendingImages = images.length > 0 ? images : null;
}

export function retrievePendingImages(): string[] | null {
  const images = pendingImages;
  pendingImages = null;
  return images;
}
