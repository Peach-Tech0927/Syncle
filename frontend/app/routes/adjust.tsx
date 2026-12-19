import OrganizerGate from "../features/scheduling/OrganizerGate";
import SchedulingPage from "../features/scheduling/SchedulingPage";

export default function Adjust() {
  return (
    <OrganizerGate>
      <SchedulingPage />
    </OrganizerGate>
  );
}
