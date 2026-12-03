import { StrictMode } from "react";
import { createRoot } from "react-dom/client";
import "./index.css";
import { Dashboard } from "./components/Dashboard";
import { FloatingPill } from "./floating-pill/FloatingPill";

const isPill = window.location.hash === "#/pill";

createRoot(document.getElementById("root")!).render(
  <StrictMode>{isPill ? <FloatingPill /> : <Dashboard />}</StrictMode>
);
