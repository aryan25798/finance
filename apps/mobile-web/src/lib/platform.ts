import { Platform } from "react-native";
import * as LocalAuthentication from "expo-local-authentication";

export async function authenticateWithBiometrics(): Promise<boolean> {
  if (Platform.OS === "web") return true;
  const compatible = await LocalAuthentication.hasHardwareAsync();
  const enrolled = await LocalAuthentication.isEnrolledAsync();
  if (!compatible || !enrolled) return true;
  const result = await LocalAuthentication.authenticateAsync({
    promptMessage: "Unlock FinLedger",
    cancelLabel: "Cancel",
    fallbackLabel: "Use passcode",
  });
  return result.success;
}
