import jwt from "jsonwebtoken";

const DEFAULT_SECRET = "super-secret-pixelforge-key-123";
const SECRET = process.env.JWT_SECRET || DEFAULT_SECRET;

export const signToken = (payload: object) => {
  return jwt.sign(payload, SECRET, { expiresIn: "7d" });
};

export const verifyToken = (token: string) => {
  try {
    return jwt.verify(token, SECRET);
  } catch (error) {
    return null;
  }
};
