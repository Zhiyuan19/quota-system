"use client";

import { useState } from "react";
import { useForm } from "react-hook-form";
import { zodResolver } from "@hookform/resolvers/zod";
import { z } from "zod";
import { Loader2 } from "lucide-react";

import { Button } from "@/components/ui/button";
import { Input } from "@/components/ui/input";
import { Label } from "@/components/ui/label";
import { Avatar, AvatarFallback, AvatarImage } from "@/components/ui/avatar";
import { useAuth } from "@/hooks/use-auth";
import { toast } from "sonner";

const profileSchema = z.object({
  nickname: z.string().min(1, "请输入昵称"),
  avatar: z.string().url("请输入有效的 URL").optional().or(z.literal("")),
});

type ProfileFormData = z.infer<typeof profileSchema>;

export default function SettingsPage() {
  const { user, updateProfile } = useAuth();
  const [isSubmitting, setIsSubmitting] = useState(false);

  const {
    register,
    handleSubmit,
    formState: { errors },
  } = useForm<ProfileFormData>({
    resolver: zodResolver(profileSchema),
    defaultValues: {
      nickname: user?.nickname || "",
      avatar: user?.avatar || "",
    },
  });

  const onSubmit = async (data: ProfileFormData) => {
    setIsSubmitting(true);
    try {
      await updateProfile({
        nickname: data.nickname,
        avatar: data.avatar || undefined,
      });
      toast.success("个人资料已更新");
    } catch {
      toast.error("更新失败，请重试");
    } finally {
      setIsSubmitting(false);
    }
  };

  const initials = user?.nickname?.slice(0, 2).toUpperCase() || "U";

  return (
    <div className="max-w-md space-y-6">
      <div>
        <h2 className="text-lg font-semibold">个人资料</h2>
        <p className="text-sm text-muted-foreground">管理你的账户信息</p>
      </div>

      <form onSubmit={handleSubmit(onSubmit)} className="space-y-4">
        {/* Avatar Preview */}
        <div className="flex items-center gap-4">
          <Avatar className="h-16 w-16">
            <AvatarImage src={user?.avatar || undefined} alt={user?.nickname} />
            <AvatarFallback className="text-lg">{initials}</AvatarFallback>
          </Avatar>
          <div className="text-sm text-muted-foreground">
            <p className="font-medium text-foreground">@{user?.username}</p>
            <p>用户名不可修改</p>
          </div>
        </div>

        {/* Nickname */}
        <div className="space-y-2">
          <Label htmlFor="nickname">昵称</Label>
          <Input id="nickname" {...register("nickname")} />
          {errors.nickname && (
            <p className="text-sm text-destructive">{errors.nickname.message}</p>
          )}
        </div>

        {/* Avatar URL */}
        <div className="space-y-2">
          <Label htmlFor="avatar">头像 URL</Label>
          <Input
            id="avatar"
            placeholder="https://example.com/avatar.png"
            {...register("avatar")}
          />
          {errors.avatar && (
            <p className="text-sm text-destructive">{errors.avatar.message}</p>
          )}
        </div>

        <Button type="submit" disabled={isSubmitting}>
          {isSubmitting && <Loader2 className="mr-2 h-4 w-4 animate-spin" />}
          保存
        </Button>
      </form>
    </div>
  );
}
