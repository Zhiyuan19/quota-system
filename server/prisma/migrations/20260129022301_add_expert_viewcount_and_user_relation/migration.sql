-- AlterTable
ALTER TABLE `experts` ADD COLUMN `viewCount` INTEGER NOT NULL DEFAULT 0;

-- AddForeignKey
ALTER TABLE `experts` ADD CONSTRAINT `experts_creatorId_fkey` FOREIGN KEY (`creatorId`) REFERENCES `users`(`id`) ON DELETE SET NULL ON UPDATE CASCADE;
