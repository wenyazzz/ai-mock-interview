import { SettingsPage } from "@/modules/accounts/pages/SettingsPage";
import { ModelsPanel } from "@/modules/model_config/components/ModelsPanel";
import { SpeechPanel } from "@/modules/model_config/components/SpeechPanel";
import { PositionsPanel } from "@/modules/positions/components/PositionsPanel";
import { Suspense } from "react";
export default function Page() {
  return (
    <Suspense>
      <SettingsPage
        modelsPanel={<ModelsPanel />}
        speechPanel={<SpeechPanel />}
        positionsPanel={<PositionsPanel />}
      />
    </Suspense>
  );
}
