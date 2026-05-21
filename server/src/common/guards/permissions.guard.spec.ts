import { ExecutionContext, ForbiddenException } from '@nestjs/common';
import { Reflector } from '@nestjs/core';
import { PermissionsGuard } from './permissions.guard';
import { PERMISSIONS_KEY } from '../decorators/permissions.decorator';

describe('PermissionsGuard', () => {
  let guard: PermissionsGuard;
  let reflector: Reflector;

  const mockReflector = {
    getAllAndOverride: jest.fn(),
  };

  const createMockContext = (user: any): ExecutionContext =>
    ({
      getHandler: jest.fn(),
      getClass: jest.fn(),
      switchToHttp: () => ({
        getRequest: () => ({ user }),
      }),
    }) as unknown as ExecutionContext;

  beforeEach(() => {
    reflector = mockReflector as unknown as Reflector;
    guard = new PermissionsGuard(reflector);
    jest.clearAllMocks();
  });

  describe('canActivate', () => {
    it('should return true when no permissions required', () => {
      mockReflector.getAllAndOverride.mockReturnValue(undefined);
      const context = createMockContext({ permissions: [] });

      expect(guard.canActivate(context)).toBe(true);
    });

    it('should return true when permissions array is empty', () => {
      mockReflector.getAllAndOverride.mockReturnValue([]);
      const context = createMockContext({ permissions: [] });

      expect(guard.canActivate(context)).toBe(true);
    });

    it('should return true when user has all required permissions', () => {
      mockReflector.getAllAndOverride.mockReturnValue([
        'user:read',
        'user:create',
      ]);
      const context = createMockContext({
        permissions: ['user:read', 'user:create', 'user:delete'],
      });

      expect(guard.canActivate(context)).toBe(true);
    });

    it('should throw ForbiddenException when user missing any required permission', () => {
      mockReflector.getAllAndOverride.mockReturnValue([
        'user:read',
        'user:delete',
      ]);
      const context = createMockContext({
        permissions: ['user:read'],
      });

      expect(() => guard.canActivate(context)).toThrow(ForbiddenException);
    });

    it('should throw ForbiddenException when user has no permissions', () => {
      mockReflector.getAllAndOverride.mockReturnValue(['user:read']);
      const context = createMockContext({ permissions: [] });

      expect(() => guard.canActivate(context)).toThrow(ForbiddenException);
    });

    it('should throw ForbiddenException when user is undefined', () => {
      mockReflector.getAllAndOverride.mockReturnValue(['user:read']);
      const context = createMockContext(undefined);

      expect(() => guard.canActivate(context)).toThrow(ForbiddenException);
    });

    it('should throw ForbiddenException when user.permissions is undefined', () => {
      mockReflector.getAllAndOverride.mockReturnValue(['user:read']);
      const context = createMockContext({ sub: 'user-id' });

      expect(() => guard.canActivate(context)).toThrow(ForbiddenException);
    });
  });
});
