import { TButton, TCheckbox } from "tokiwagi-ui/react";

export function RegistrationActions({ defaultChecked = true }: { defaultChecked?: boolean }) {
  return (
    <div className="register-actions register-review-actions">
      <TButton type="submit" tone="rose" weight="bold" className="register-primary">
        登録内容を確認
      </TButton>
      <TCheckbox
        name="register_google_calendar"
        label="Googleカレンダーに登録する"
        tone="rose"
        defaultChecked={defaultChecked}
      />
    </div>
  );
}
